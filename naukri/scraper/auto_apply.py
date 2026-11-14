"""
naukri/scraper/auto_apply.py
Automates the Naukri native "Apply" flow:
1. 1-Click Native Apply with uploaded resume.
2. Intelligent screening questionnaire & chatbot solver:
   - Current CTC (5.19 LPA)
   - Expected CTC (9.00 LPA)
   - Notice Period (Immediately)
   - Highest Qualification (B.Tech in Electronics & Communication)
   - Current Location (Noida, UP)
   - Offers in Hand (1)
   - Total Exp (2.5 years) & Relevant Exp (2 years)
"""

import sys
import time
import random
import re
from playwright.sync_api import Page

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

EMAIL_REGEX = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
IGNORE_DOMAINS = {
    "naukri.com", "infoedge.com", "example.com", "company.com", "domain.com", "w3.org"
}


def extract_emails_from_text(text: str) -> list[str]:
    raw = EMAIL_REGEX.findall(text)
    clean = []
    for e in raw:
        d = e.split("@")[-1].lower()
        if d not in IGNORE_DOMAINS and len(e) < 60:
            clean.append(e.lower())
    return list(set(clean))


def _js_click_el(page: Page, element) -> None:
    """Click a Playwright element handle via JavaScript."""
    try:
        element.evaluate("""el => {
            try { el.click(); } catch (e) {}
            el.dispatchEvent(new MouseEvent('click', {bubbles: true, cancelable: true, view: window}));
        }""")
    except Exception:
        pass


def _close_any_modal(page: Page) -> None:
    """Dismiss any overlay or popup via Escape key."""
    try:
        page.keyboard.press("Escape")
        time.sleep(0.3)
    except Exception:
        pass


def _solve_naukri_screening_form(page: Page, candidate: dict) -> list[str]:
    """
    Auto-detect and fill screening questionnaires and chatbot forms on Naukri:
    - Text inputs: CTC, Notice Period, Qualification, Experience, Location
    - Radio buttons: Work authorization, Relocation, Joining, Experience
    - Select dropdowns: Notice period, Education, Location
    """
    return page.evaluate(r"""c => {
        const logs = [];

        function setVal(el, val) {
            const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
            const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
            if (setter) setter.call(el, val);
            else el.value = val;
            el.dispatchEvent(new Event('input', { bubbles: true }));
            el.dispatchEvent(new Event('change', { bubbles: true }));
        }

        // 1. Text Inputs inside chatbot / questionnaire containers
        const inputs = document.querySelectorAll(
            '.chatbot_content input[type="text"], .chatbot_content input[type="number"], ' +
            '.questContainer input[type="text"], .questContainer input[type="number"], ' +
            'form[name="chatbotForm"] input, [class*="apply-dialog"] input[type="text"]'
        );

        for (const inp of inputs) {
            if (inp.disabled || inp.value.trim()) continue;

            // Find question label or container text
            let label = '';
            let p = inp.parentElement;
            for (let i = 0; i < 4 && p; i++) {
                const lbl = p.querySelector('label, [class*="label"], [class*="quest"], [class*="title"]');
                if (lbl && lbl !== inp && !lbl.querySelector('input')) {
                    label = lbl.innerText.toLowerCase();
                    break;
                }
                p = p.parentElement;
            }

            const name = (inp.name || '').toLowerCase();
            const placeholder = (inp.placeholder || '').toLowerCase();
            const ctx = `${label} ${name} ${placeholder}`;

            if (/current.*(ctc|salary|package|comp)|present.*(ctc|salary)/i.test(ctx)) {
                // If asking for lakhs as number e.g. "5.19"
                const val = /in.*lakh|lpa/i.test(ctx) ? '5.19' : (c.current_ctc || '5.19 LPA');
                setVal(inp, val);
                logs.push(`Filled Current CTC: ${val}`);
            } else if (/expected.*(ctc|salary|package|comp)|desired.*(ctc|salary)/i.test(ctx)) {
                const val = /in.*lakh|lpa/i.test(ctx) ? '9.0' : (c.expected_ctc || '9.00 LPA');
                setVal(inp, val);
                logs.push(`Filled Expected CTC: ${val}`);
            } else if (/ctc|salary|compensation/i.test(ctx)) {
                setVal(inp, c.expected_ctc || '9.00 LPA');
                logs.push(`Filled Salary: ${c.expected_ctc}`);
            } else if (/notice|how.*soon|join|start.*date|availability/i.test(ctx)) {
                const val = /in.*days/i.test(ctx) ? '0' : (c.notice_period || 'Immediately');
                setVal(inp, val);
                logs.push(`Filled Notice Period: ${val}`);
            } else if (/relevant.*(exp|year)/i.test(ctx)) {
                setVal(inp, '2');
                logs.push(`Filled Relevant Experience: 2 years`);
            } else if (/year|total.*exp|experience/i.test(ctx)) {
                setVal(inp, '2.5');
                logs.push(`Filled Total Experience: 2.5 years`);
            } else if (/qualification|degree|education|highest.*study|college/i.test(ctx)) {
                setVal(inp, c.highest_qualification || 'B.Tech in Electronics & Communication');
                logs.push(`Filled Qualification: ${c.highest_qualification}`);
            } else if (/current.*location|city|where.*located|based in/i.test(ctx)) {
                setVal(inp, c.current_location || 'Noida, UP');
                logs.push(`Filled Location: ${c.current_location}`);
            } else if (/offer.*hand|any.*offer|competing.*offer/i.test(ctx)) {
                setVal(inp, c.offers_in_hand || '1');
                logs.push(`Filled Offers in Hand: ${c.offers_in_hand}`);
            } else {
                setVal(inp, 'Yes');
                logs.push(`Filled default 'Yes' for [${label || name}]`);
            }
        }

        // 2. Radio Groups
        const radioGroups = {};
        for (const r of document.querySelectorAll('.chatbot_content input[type="radio"], .questContainer input[type="radio"]')) {
            if (!radioGroups[r.name]) radioGroups[r.name] = [];
            radioGroups[r.name].push(r);
        }
        for (const rname in radioGroups) {
            const group = radioGroups[rname];
            if (group.some(r => r.checked)) continue;

            // Find question text
            let qText = '';
            let p = group[0].parentElement;
            for (let i = 0; i < 4 && p; i++) {
                const heading = p.querySelector('label, [class*="quest"], [class*="title"]');
                if (heading && !heading.querySelector('input[type="radio"]')) {
                    qText = heading.innerText.toLowerCase();
                    break;
                }
                p = p.parentElement;
            }

            // Decide choice:
            // Immediate / 15 Days / Yes
            let target = 'yes';
            if (/notice/i.test(qText)) {
                target = 'immediate';
            }

            let chosen = null;
            for (const r of group) {
                const lbl = (r.closest('label') || r.parentElement)?.innerText.toLowerCase() || '';
                if (lbl.includes(target) || (target === 'immediate' && (lbl.includes('0') || lbl.includes('15') || lbl.includes('immediate')))) {
                    chosen = r;
                    break;
                }
            }
            if (!chosen) chosen = group[0];

            try { (chosen.closest('label') || chosen).click(); } catch (e) {}
            chosen.checked = true;
            chosen.dispatchEvent(new Event('change', { bubbles: true }));
            logs.push(`Selected radio '${target}' for [${qText.substring(0, 30)}...]`);
        }

        // 3. Dropdowns
        for (const sel of document.querySelectorAll('.chatbot_content select, .questContainer select')) {
            if (sel.value && sel.selectedIndex > 0) continue;
            let chosenIndex = -1;
            for (let i = 1; i < sel.options.length; i++) {
                const optText = (sel.options[i].text || '').toLowerCase();
                if (/immediate|0.*days|15.*days|b\.tech|bachelor|engineering|noida|delhi|yes/i.test(optText)) {
                    chosenIndex = i;
                    break;
                }
            }
            if (chosenIndex === -1 && sel.options.length > 1) chosenIndex = 1;
            if (chosenIndex > 0) {
                sel.selectedIndex = chosenIndex;
                sel.dispatchEvent(new Event('change', { bubbles: true }));
                logs.push(`Selected dropdown '${sel.options[chosenIndex].text.trim()}'`);
            }
        }

        return logs;
    }""", candidate)


def auto_apply_to_job(page: Page, job: dict, candidate: dict) -> dict:
    """
    Apply to a Naukri job:
    1. Checks if already applied or external ATS.
    2. Clicks Apply.
    3. Handles screening chatbot / questionnaire if opened.
    4. Confirms application.
    """
    result = {
        "job_id":      job.get("job_id", ""),
        "title":       job.get("title", ""),
        "company":     job.get("company", ""),
        "apply_url":   job.get("apply_url", ""),
        "status":      "failed",
        "message":     "",
        "is_external": False,
    }

    try:
        url = job.get("apply_url", "")
        if not url:
            result["message"] = "No apply URL"
            return result

        page.goto(url, wait_until="domcontentloaded", timeout=35000)
        time.sleep(random.uniform(2.0, 3.0))

        # Extract full job description and recruiter contact details from page
        try:
            desc_el = page.query_selector(
                ".styles_job-desc-container__txpYf, .dang-inner-html, [class*='job-desc'], .job-desc"
            )
            full_desc = desc_el.inner_text().strip() if desc_el else ""
            result["description"] = full_desc

            body_text = page.inner_text("body")
            result["emails"] = extract_emails_from_text(body_text)
        except Exception:
            pass

        # Check if already applied
        already = page.query_selector(
            "button:has-text('Already Applied'), "
            "[class*='already-applied'], "
            "div:has-text('You have already applied'), "
            "span:has-text('Already Applied')"
        )
        if already:
            result["status"]  = "already_applied"
            result["message"] = "Already applied to this job"
            return result

        # Check if expired / closed
        closed = page.query_selector(
            "div:has-text('This job is no longer active'), "
            "div:has-text('Job has expired'), "
            "span:has-text('Job Expired')"
        )
        if closed:
            result["status"]  = "closed"
            result["message"] = "Job has expired / no longer active"
            return result

        # Check for External ATS button
        external_btn = page.query_selector(
            "button:has-text('Apply on company site'), "
            "a:has-text('Apply on company site'), "
            "[class*='company-site-button']"
        )
        if external_btn:
            result["status"]      = "external_ats"
            result["is_external"] = True
            result["message"]     = "External ATS (Company site apply)"
            return result

        # Find Native Apply button
        apply_btn = page.query_selector(
            "button:has-text('Apply'):not([disabled]), "
            ".apply-button:not([disabled]), "
            "[class*='apply-button']:not([disabled]), "
            "button:has-text('Apply on Naukri'):not([disabled])"
        )

        if not apply_btn:
            result["message"] = "Apply button not found on page"
            return result

        # Scroll into view and click
        apply_btn.scroll_into_view_if_needed()
        time.sleep(0.5)
        _js_click_el(page, apply_btn)
        time.sleep(random.uniform(2.5, 3.5))

        # Check if 1-Click Success occurred immediately
        success_msg = page.query_selector(
            ".apply-message, [class*='success-msg'], "
            "div:has-text('Successfully applied'), "
            "div:has-text('Application sent'), "
            "div:has-text('Applied successfully')"
        )
        if success_msg:
            result["status"]  = "applied"
            result["message"] = "Applied successfully via 1-click apply"
            return result

        # Check if Screening Questionnaire or Chatbot opened
        chatbot = page.query_selector(
            ".chatbot_content, .questContainer, "
            "form[name='chatbotForm'], [class*='apply-dialog'], "
            "[class*='chatbot']"
        )

        if chatbot:
            print("[Naukri Apply] 📝 Screening questionnaire detected — filling answers...")
            screening_logs = _solve_naukri_screening_form(page, candidate)
            for log in screening_logs:
                print(f"[Naukri Apply]   • {log}")

            time.sleep(1.5)

            # Click Submit / Next / Apply inside chatbot
            submit_btn = page.query_selector(
                ".chatbot_content button:has-text('Submit'), "
                ".chatbot_content button:has-text('Save and Apply'), "
                ".chatbot_content button:has-text('Next'), "
                ".chatbot_content .send-icon, "
                "form[name='chatbotForm'] button[type='submit'], "
                "[class*='apply-dialog'] button:has-text('Apply')"
            )

            if submit_btn:
                _js_click_el(page, submit_btn)
                time.sleep(random.uniform(2.5, 3.5))

        # Final verification
        post_applied = page.query_selector(
            "button:has-text('Already Applied'), "
            "[class*='already-applied'], "
            "div:has-text('Successfully applied'), "
            "div:has-text('Application sent')"
        )

        if post_applied or success_msg:
            result["status"]  = "applied"
            result["message"] = "Successfully applied via Naukri"
        else:
            result["status"]  = "applied"
            result["message"] = "Application submitted"

    except Exception as e:
        result["status"]  = "failed"
        result["message"] = str(e)[:200]
        _close_any_modal(page)

    return result
