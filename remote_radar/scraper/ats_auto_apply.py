"""
remote_radar/scraper/ats_auto_apply.py
Automated Playwright form-filler & submitter for Ashby, Greenhouse, and Lever job forms.
Uploads resume PDF, fills candidate info, handles India relocation / visa sponsorship questions,
and answers custom screening fields via rule-based logic + Ollama AI fallback.
"""

import os
import re
from pathlib import Path
from playwright.sync_api import sync_playwright, Page

from wellfound.scraper.auto_apply import _generate_ai_screening_answer


def _fill_ats_form_js(page: Page, candidate: dict) -> list[str]:
    """Fill standard text/tel/email/url inputs, radios, and checkboxes on Ashby/Greenhouse/Lever."""
    return page.evaluate("""(c) => {
        const logs = [];
        const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
        const nativeTASetter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;

        const setVal = (el, val) => {
            if (!el || val === undefined || val === null) return;
            try {
                if (el.tagName === 'TEXTAREA') nativeTASetter.call(el, String(val));
                else nativeSetter.call(el, String(val));
            } catch (_) { el.value = String(val); }
            el.dispatchEvent(new Event('input', { bubbles: true }));
            el.dispatchEvent(new Event('change', { bubbles: true }));
        };

        const getLabel = (el) => {
            if (el.id) {
                const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
                if (lbl && lbl.innerText) return lbl.innerText.trim();
            }
            const wrap = el.closest('label, fieldset, [class*="field"], [class*="Field"], div[class*="question"]');
            if (wrap) {
                const cloned = wrap.cloneNode(true);
                cloned.querySelectorAll('input, textarea, select').forEach(n => n.remove());
                const t = (cloned.innerText || '').trim();
                if (t) return t.split('\\n')[0].trim();
            }
            return el.getAttribute('aria-label') || el.placeholder || el.name || '';
        };

        // 1. Standard text/email/tel/url/number inputs
        for (const inp of document.querySelectorAll('input[type="text"], input[type="email"], input[type="tel"], input[type="url"], input[type="number"], input:not([type])')) {
            if (inp.disabled || inp.type === 'hidden' || inp.value.trim()) continue;
            const ctx = `${getLabel(inp)} ${inp.name || ''} ${inp.id || ''} ${inp.placeholder || ''}`.toLowerCase();

            if (/first.*name|given.*name/.test(ctx)) {
                setVal(inp, c.first_name);
                logs.push(`first_name=${c.first_name}`);
            } else if (/last.*name|family.*name|surname/.test(ctx)) {
                setVal(inp, c.last_name);
                logs.push(`last_name=${c.last_name}`);
            } else if (/_systemfield_name|full.*name|^name$|your name/.test(ctx) && !/company|org|user/.test(ctx)) {
                setVal(inp, c.name);
                logs.push(`name=${c.name}`);
            } else if (/_systemfield_email|e-?mail/.test(ctx)) {
                setVal(inp, c.email);
                logs.push(`email=${c.email}`);
            } else if (/phone|mobile|tel/.test(ctx)) {
                setVal(inp, c.phone10);
                logs.push(`phone=${c.phone10}`);
            } else if (/linkedin/.test(ctx)) {
                if (c.linkedin) { setVal(inp, c.linkedin); logs.push('linkedin'); }
            } else if (/github/.test(ctx)) {
                if (c.github) { setVal(inp, c.github); logs.push('github'); }
            } else if (/portfolio|website|personal site|url/.test(ctx)) {
                const u = c.portfolio || c.github || c.linkedin;
                if (u) { setVal(inp, u); logs.push('portfolio'); }
            } else if (/location|city|country|where.*based|reside|start typing/.test(ctx)) {
                setVal(inp, c.location);
                logs.push(`location=${c.location}`);
            } else if (/current.*company|organization|employer/.test(ctx)) {
                setVal(inp, 'Freelance / AI Engineer');
                logs.push('org');
            } else if (/notice/.test(ctx)) {
                setVal(inp, c.notice_period);
                logs.push('notice');
            } else if (/salary|ctc|compensation/.test(ctx)) {
                setVal(inp, c.expected_ctc);
                logs.push('salary');
            } else if (/years?.*exp|total.*exp/.test(ctx)) {
                setVal(inp, '2.5');
                logs.push('exp=2.5');
            }
        }

        // 2. Radio / Yes-No buttons (Relocation = Yes, Sponsorship = Yes if asked)
        const radioGroups = new Map();
        for (const r of document.querySelectorAll('input[type="radio"]:not([disabled])')) {
            const key = r.name || (r.closest('fieldset, div[class*="field"]')?.innerText || '').slice(0, 60);
            if (!radioGroups.has(key)) radioGroups.set(key, []);
            radioGroups.get(key).push(r);
        }
        for (const [grpName, radios] of radioGroups.entries()) {
            if (radios.some(r => r.checked)) continue;
            const grpWrap = radios[0].closest('fieldset, [role="radiogroup"], div[class*="field"], div[class*="question"]');
            const qText = (grpWrap ? grpWrap.innerText : grpName).toLowerCase();
            let target = 'yes';
            if (/require.*sponsorship|need.*sponsorship|visa sponsorship/.test(qText)) target = 'yes';
            else if (/authorized.*work.*in.*(us|united states|uk|canada|eu)|citizen|clearance|felony|criminal|previously.*employed|former.*employee/.test(qText)) target = 'no';
            else if (/relocat|commute|onsite|hybrid|18|legal/.test(qText)) target = 'yes';

            for (const r of radios) {
                const lbl = (r.closest('label')?.innerText || r.value || '').toLowerCase();
                if (lbl.includes(target)) {
                    r.click();
                    logs.push(`radio(${target})`);
                    break;
                }
            }
        }

        // 2b. Ashby-style <button>Yes</button> / <button>No</button> question groups
        for (const grp of document.querySelectorAll('[class*="fieldEntry"], [class*="yesno"], div[class*="question"]')) {
            const btns = Array.from(grp.querySelectorAll('button')).filter(b => /^(yes|no)$/i.test((b.innerText || '').trim()));
            if (btns.length !== 2) continue;
            if (btns.some(b => b.getAttribute('aria-pressed') === 'true' || /active|selected/i.test(b.className))) continue;
            const qText = (grp.innerText || '').toLowerCase();
            let target = 'yes';
            if (/require.*sponsorship|need.*sponsorship|visa sponsorship/.test(qText)) target = 'yes';
            else if (/authorized.*work.*in.*(us|united states|uk|canada|eu)|citizen|clearance|previously.*employed|former.*employee/.test(qText)) target = 'no';
            const pick = btns.find(b => (b.innerText || '').trim().toLowerCase() === target);
            if (pick) {
                pick.click();
                logs.push(`btn(${target})`);
            }
        }

        // 3. Native select dropdowns
        for (const sel of document.querySelectorAll('select:not([disabled])')) {
            if (sel.selectedIndex > 0) continue;
            let idx = -1;
            for (let i = 1; i < sel.options.length; i++) {
                const t = (sel.options[i].text || '').toLowerCase();
                if (/india|yes|relocate|remote|bachelor|decline|prefer not/.test(t)) {
                    idx = i;
                    break;
                }
            }
            if (idx > 0) {
                sel.selectedIndex = idx;
                sel.dispatchEvent(new Event('change', { bubbles: true }));
                logs.push(`select(${sel.options[idx].text.trim().slice(0, 20)})`);
            }
        }

        // 4. Consent / privacy checkboxes
        for (const cb of document.querySelectorAll('input[type="checkbox"]:not([disabled])')) {
            if (cb.checked) continue;
            const lbl = (getLabel(cb) || '').toLowerCase();
            if (/agree|consent|privacy|terms|acknowledge|certify|confirm/.test(lbl)) {
                cb.click();
                logs.push('consent');
            }
        }
        return logs;
    }""", candidate)


def _answer_remaining_textareas(page: Page, job: dict, candidate: dict, ollama_base: str, ollama_model: str):
    """Fill any remaining empty required textareas using rule-based answers + Ollama."""
    areas = page.query_selector_all("textarea:not([disabled])")
    for ta in areas:
        try:
            if (ta.input_value() or "").strip():
                continue
            label = ta.evaluate("""el => {
                const w = el.closest('fieldset, [class*="field"], [class*="Field"], div[class*="question"]') || el.parentElement;
                return w ? w.innerText.split('\\n')[0].trim() : (el.placeholder || el.name || '');
            }""")
            if not label:
                continue
            ans = _generate_ai_screening_answer(
                question=label,
                candidate=candidate,
                job=job,
                ollama_base=ollama_base,
                ollama_model=ollama_model,
            )
            if ans:
                ta.fill(ans)
        except Exception:
            pass


def auto_apply_ats_jobs(jobs: list[dict], config, db, max_applies: int) -> dict:
    """
    Open Ashby / Greenhouse / Lever application pages in Playwright, upload resume,
    fill forms + screening questions, and submit automatically.
    """
    summary = {"applied": 0, "failed": 0, "skipped": 0}
    ats_jobs = [j for j in jobs if j.get("ats_type") in ("ashby", "greenhouse", "lever")][:max_applies]
    if not ats_jobs:
        return summary

    resume_path = str((Path(__file__).resolve().parent.parent.parent / config.RESUME_PATH).resolve())
    if not os.path.exists(resume_path):
        print(f"[ATS Apply] ❌ Resume not found at {resume_path}")
        return summary

    digits = re.sub(r"\D", "", config.YOUR_MOBILE or "9431853882")
    phone10 = digits[-10:] if len(digits) >= 10 else digits
    name_parts = (config.YOUR_NAME or "Abhishek Kumar").split()

    candidate = {
        "name":             config.YOUR_NAME,
        "first_name":       name_parts[0],
        "last_name":        name_parts[-1] if len(name_parts) > 1 else "Kumar",
        "email":            config.SMTP_EMAIL or "abhishekkumarnwd71@gmail.com",
        "mobile":           phone10,
        "phone10":          phone10,
        "linkedin":         config.YOUR_LINKEDIN,
        "github":           config.YOUR_GITHUB,
        "portfolio":        config.YOUR_PORTFOLIO,
        "location":         config.CURRENT_LOCATION or "Noida, India",
        "current_location": config.CURRENT_LOCATION or "Noida, India",
        "current_ctc":      config.CURRENT_CTC,
        "expected_ctc":     config.EXPECTED_CTC,
        "notice_period":    config.NOTICE_PERIOD,
        "role":             config.YOUR_ROLE,
        "skills":           config.YOUR_SKILLS,
        "exp":              config.YOUR_EXPERIENCE,
        "relevant_exp":     config.RELEVANT_EXPERIENCE,
    }

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=config.HEADLESS)
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()

        for i, job in enumerate(ats_jobs, 1):
            url = job.get("apply_url", "")
            title = job.get("title", "")
            comp = job.get("company", "")
            ats = job.get("ats_type", "")
            if not url:
                continue

            # Ashby job URLs may need /application suffix if not already present
            if ats == "ashby" and "/application" not in url:
                url = url.rstrip("/") + "/application"

            print(f"\n[ATS Apply] [{i}/{len(ats_jobs)}] ({ats.upper()}) {title} @ {comp}")
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(2000)

                # On Greenhouse / Lever job detail pages, click 'Apply' button if form isn't visible yet
                if not page.query_selector('input[type="file"], form input[type="email"]'):
                    apply_link = page.query_selector(
                        'a:has-text("Apply for this job"), a:has-text("Apply Now"), button:has-text("Apply")'
                    )
                    if apply_link:
                        apply_link.click()
                        page.wait_for_timeout(2000)

                # Upload resume PDF (prefer #_systemfield_resume on Ashby over autofill widget)
                resume_inp = page.query_selector('input#_systemfield_resume, input[name*="resume"][type="file"]')
                if resume_inp:
                    resume_inp.set_input_files(resume_path)
                    page.wait_for_timeout(1200)
                else:
                    file_inputs = page.query_selector_all('input[type="file"]')
                    if file_inputs:
                        file_inputs[-1].set_input_files(resume_path)
                        page.wait_for_timeout(1200)

                # Fill inputs, radios, selects, consent checkboxes
                logs = _fill_ats_form_js(page, candidate)
                _answer_remaining_textareas(page, job, candidate, config.OLLAMA_BASE_URL, config.OLLAMA_MODEL)
                if logs:
                    print(f"[ATS Apply] 📝 Filled: {', '.join(logs[:8])}")

                # Submit form
                submit_btn = page.query_selector(
                    'button[type="submit"], input[type="submit"], button:has-text("Submit Application"), button:has-text("Submit")'
                )
                if not submit_btn:
                    print("[ATS Apply] ⚠️  Submit button not found (possible multi-step/custom portal)")
                    db.save_application({"job_id": job["job_id"], "title": title, "company": comp, "ats_type": ats, "status": "failed", "message": "Submit button not found"})
                    summary["failed"] += 1
                    continue

                submit_btn.click()
                page.wait_for_timeout(4000)

                body_low = (page.locator("body").inner_text(timeout=3000) or "").lower()
                if any(ok in body_low for ok in (
                    "application has been submitted", "application submitted",
                    "thank you for applying", "thanks for applying",
                    "received your application", "we have received your application",
                    "successfully submitted",
                )):
                    print("[ATS Apply] ✅ Submitted!")
                    db.save_application({"job_id": job["job_id"], "title": title, "company": comp, "ats_type": ats, "status": "applied", "message": f"Submitted via {ats}"})
                    summary["applied"] += 1
                else:
                    has_captcha = bool(page.query_selector('[name="g-recaptcha-response"], .g-recaptcha, .h-captcha, [name="cf-turnstile-response"]'))
                    msg = "CAPTCHA gated — submit manually via CSV link" if has_captcha else "Confirmation text not seen"
                    print(f"[ATS Apply] ⚠️  {msg}")
                    db.save_application({"job_id": job["job_id"], "title": title, "company": comp, "ats_type": ats, "status": "failed", "message": msg})
                    summary["failed"] += 1

            except Exception as e:
                print(f"[ATS Apply] ❌ Error: {str(e)[:120]}")
                db.save_application({"job_id": job["job_id"], "title": title, "company": comp, "ats_type": ats, "status": "failed", "message": str(e)[:150]})
                summary["failed"] += 1

            page.wait_for_timeout(config.DELAY_BETWEEN_ACTIONS * 1000)

        browser.close()
    return summary
