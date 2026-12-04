"""
naukrigulf/scraper/auto_apply.py
Automates Naukrigulf.com Easy Apply + screening questions with Ollama AI fallback
and logs Q&A to logs/screening_qa_log.json.
"""

import re
import time
import random
from playwright.sync_api import Page

from naukri.scraper.auto_apply import generate_ai_screening_answer, _solve_naukri_screening_form
from utils.qa_logger import log_qa_entry, update_job_qa_status


def _check_nationality_ineligible(page_text: str) -> str | None:
    low = (page_text or "").lower()
    m = re.search(r"nationality\s*\n+\s*([^\n]+)", low)
    if m:
        nat = m.group(1).strip()
        if "indian" in nat or "any nationality" in nat:
            return None
        if any(k in nat for k in ("uae national", "emirati", "gcc national", "saudi national")):
            return f"Nationality restricted ({nat})"
    if any(k in low for k in ("emiratisation", "uae nationals only", "only for uae nationals", "emirati only")):
        return "Emiratisation / UAE nationals only"
    return None


def auto_apply_to_job(
    page: Page,
    job: dict,
    candidate: dict,
    ollama_base: str = "",
    ollama_model: str = "",
) -> dict:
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
        time.sleep(random.uniform(2.5, 3.5))

        if "/login" in (page.url or "").lower():
            result["status"]  = "session_expired"
            result["message"] = "Naukrigulf session expired — re-run naukrigulf/tools/save_session.py"
            return result

        body_text = ""
        try:
            body_text = page.locator("body").inner_text(timeout=3000)
        except Exception:
            pass
        body_low = body_text.lower()

        if any(p in body_low for p in ("job you are looking for is expired", "page not found", "no longer accepting", "job has expired")):
            result["status"]  = "closed"
            result["message"] = "Job expired or closed"
            return result

        nat_err = _check_nationality_ineligible(body_text)
        if nat_err:
            result["status"]  = "ineligible"
            result["message"] = nat_err
            return result

        # Check already applied
        if page.query_selector("button:has-text('Applied'), span:has-text('Applied on'), div:has-text('Already Applied')"):
            result["status"]  = "already_applied"
            result["message"] = "Already applied on Naukrigulf"
            return result

        # Find Easy Apply / Apply button
        apply_btn = page.query_selector(
            "button:has-text('Easy Apply'), a:has-text('Easy Apply'), "
            "button:has-text('Apply'):not([disabled]), a:has-text('Apply Now')"
        )
        if not apply_btn:
            ext_btn = page.query_selector("a:has-text('Apply on Company'), button:has-text('Apply on Company')")
            if ext_btn:
                result["status"]      = "external_ats"
                result["is_external"] = True
                result["message"]     = f"External ATS: {ext_btn.get_attribute('href') or url}"
                return result
            result["message"] = "Easy Apply button not found"
            return result

        btn_txt = (apply_btn.inner_text() or "").strip().lower()
        if "company" in btn_txt:
            result["status"]      = "external_ats"
            result["is_external"] = True
            result["message"]     = f"External ATS: {url}"
            return result

        # Click Easy Apply (watch for popup/new tab redirect)
        pages_before = len(page.context.pages)
        try:
            apply_btn.click(timeout=5000)
        except Exception:
            page.evaluate("el => el.click()", apply_btn)
        time.sleep(random.uniform(2.5, 4.0))

        if len(page.context.pages) > pages_before:
            new_pg = page.context.pages[-1]
            ext_url = new_pg.url or url
            try:
                new_pg.close()
            except Exception:
                pass
            result["status"]      = "external_ats"
            result["is_external"] = True
            result["message"]     = f"External ATS: {ext_url}"
            return result

        if "naukrigulf.com" not in (page.url or "").lower():
            result["status"]      = "external_ats"
            result["is_external"] = True
            result["message"]     = f"External ATS: {page.url}"
            return result

        # Handle any screening modal/questionnaire if it opened
        for _ in range(5):
            modal = page.query_selector(".chatbot_Drawer, .questContainer, [class*='applyModal'], [role='dialog']")
            if not modal or not modal.is_visible():
                break

            form_logs = _solve_naukri_screening_form(page, candidate)
            for fl in form_logs:
                print(f"[NaukriGulf Apply] 📝 {fl}")
                log_qa_entry("naukrigulf", job, fl, fl, field_type="dom_form", solver="dom")

            # Answer any open textareas inside dialog
            for ta in modal.query_selector_all("textarea, input[type='text']"):
                try:
                    if not ta.is_visible() or (ta.input_value() or "").strip():
                        continue
                    q_txt = ta.evaluate("el => (el.closest('div,fieldset,label')?.innerText || el.placeholder || '').split('\\n')[0].trim()")
                    if not q_txt:
                        continue
                    ans = generate_ai_screening_answer(q_txt, candidate, job, ollama_base, ollama_model)
                    ta.fill(ans)
                    log_qa_entry("naukrigulf", job, q_txt, ans, field_type="modal_text", solver="ai" if ollama_base else "rule")
                except Exception:
                    pass

            submit_btn = modal.query_selector("button:has-text('Submit'), button:has-text('Apply'), button:has-text('Save'), button[type='submit']")
            if submit_btn:
                try:
                    submit_btn.click(timeout=2000)
                except Exception:
                    page.evaluate("el => el.click()", submit_btn)
                time.sleep(2.5)
            else:
                break

        # Verify confirmation strictly (must see applied confirmation text, not just missing button)
        post_low = (page.locator("body").inner_text(timeout=3000) or "").lower()
        if any(ok in post_low for ok in (
            "successfully applied", "application has been sent",
            "already applied", "you have applied", "thank you for applying",
        )):
            result["status"]  = "applied"
            result["message"] = "Applied via Naukrigulf Easy Apply"
        else:
            result["status"]  = "failed"
            result["message"] = "Application not confirmed after clicking Easy Apply"

    except Exception as e:
        result["status"]  = "failed"
        result["message"] = str(e)[:200]
    finally:
        update_job_qa_status("naukrigulf", job.get("job_id", ""), result["status"])

    return result
