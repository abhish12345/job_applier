"""
naukrigulf/main.py
─────────────────────────────────────────────────────────────────
Naukrigulf.com (UAE / Dubai) Job Application Automator
Scrape → Filter (<= 3 yrs + Keywords + No Emiratisation) →
  Easy Apply + Screening AI → Extract & Send Recruiter Emails
"""

import re
import sys
import time
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from naukrigulf.config import NaukriGulfConfig as Config
from naukrigulf.session.session_manager import get_authenticated_browser
from naukrigulf.scraper.job_scraper import scrape_naukrigulf_jobs
from naukrigulf.scraper.auto_apply import auto_apply_to_job
from naukrigulf.database.mongo_handler import NaukriGulfMongoHandler
from naukri.main import is_job_relevant, extract_emails_from_text, generate_cold_email
from ai.ollama_handler import check_ollama_status, warmup_ollama, generate_subject_line
from mailer.smtp_handler import SMTPHandler
from mailer.email_verifier import verify_email


def print_banner():
    print("""
╔══════════════════════════════════════════════════════════╗
║      Naukrigulf (UAE / Dubai) AI Job Automator           ║
║      Scrape → Filter → Easy Apply + AI Email → Send      ║
╚══════════════════════════════════════════════════════════╝
    """)


def is_ng_job_relevant(job: dict) -> bool:
    if not is_job_relevant(job, Config.TARGET_ROLE_KEYWORDS, Config.MAX_TARGET_EXPERIENCE):
        return False
    title_low = (job.get("title") or "").lower()
    if any(t in title_low for t in (
        "uae national", "emirati", "saudi national",
        "account executive", "interior design", "sales", "marketing", "recruiter",
    )):
        return False
    if any(re.search(r"\b" + re.escape(t) + r"\b", title_low) for t in (
        "svp", "evp", "avp", "professor", "adjunct", "faculty", "lecturer", "dean", "hr",
    )):
        return False
    posted = (job.get("posted_date") or "").lower()
    if Config.FRESHNESS_DAYS > 0 and "30+" in posted and Config.FRESHNESS_DAYS <= 30:
        return False
    return True


def run_pipeline():
    print_banner()
    start_time = datetime.now()
    Config.display()

    ollama = check_ollama_status()
    if ollama["running"] and ollama["model_available"]:
        print(f"[Init] ✅ Ollama running | Model '{Config.OLLAMA_MODEL}' available")
        warmup_ollama(Config.OLLAMA_BASE_URL, Config.OLLAMA_MODEL)
    else:
        print("[Init] ⚠️  Ollama unavailable — using deterministic profile fallbacks")

    db = NaukriGulfMongoHandler(
        uri=Config.MONGO_URI,
        db_name=Config.MONGO_DB,
        jobs_col=Config.NG_JOBS_COLLECTION,
        applied_col=Config.NG_APPLIED_COLLECTION,
        emails_col=Config.NG_EMAILS_COLLECTION,
        sent_col=Config.NG_SENT_COLLECTION,
    )

    browser_bundle = None
    try:
        # ── STEP 1: Scrape or Load Backlog ───────────────────────
        if Config.SCRAPE_MODE:
            print("\n[Step 1] Scraping Naukrigulf.com (UAE / Dubai)...")
            browser_bundle = get_authenticated_browser(Config.HEADLESS)
            playwright, browser, context, page = browser_bundle
            all_jobs = scrape_naukrigulf_jobs(
                page,
                keywords=Config.KEYWORDS,
                locations=Config.LOCATIONS,
                pages_per_search=Config.PAGES_PER_SEARCH,
            )
            eligible = [j for j in all_jobs if is_ng_job_relevant(j)]
            new_saved = sum(1 for j in eligible if db.save_job(j))
            print(f"[Step 1] 💾 {new_saved} new relevant jobs saved ({len(all_jobs) - len(eligible)} filtered out)")
        else:
            print("\n[Step 1] Loading saved jobs from MongoDB (NG_SCRAPE_MODE=false)...")
            all_jobs = list(db.jobs.find({}))
            print(f"[Step 1] 📂 Loaded {len(all_jobs)} jobs")

        # ── STEP 2: Filter & Clean Collection ────────────────────
        relevant = [j for j in all_jobs if is_ng_job_relevant(j)]
        rejected_ids = [
            doc["job_id"]
            for doc in (db.jobs.find({}) if Config.SCRAPE_MODE else all_jobs)
            if doc.get("job_id") and not is_ng_job_relevant(doc)
        ]
        cleaned = db.clean_irrelevant_jobs(rejected_ids)
        if cleaned:
            print(f"[Step 2] 🧹 Cleaned {cleaned} irrelevant/over-exp jobs from ng_scraped_jobs")
        print(f"[Step 2] 🎯 {len(relevant)} jobs match your <= {Config.MAX_TARGET_EXPERIENCE:.0f}y profile")

        # ── STEP 3: Auto-Apply (Easy Apply) ──────────────────────
        applied_count, external_count = 0, 0
        external_links: list[dict] = []
        if Config.AUTO_APPLY and relevant:
            used_24h = db.get_applies_last_24h()
            rem_quota = max(0, Config.MAX_APPLIES_PER_DAY - used_24h)
            relevant_ids = {j.get("job_id") for j in relevant}
            pending = [j for j in db.get_jobs_not_applied(Config.APPLY_COOLDOWN_DAYS) if j.get("job_id") in relevant_ids][:rem_quota]
            print(f"\n[Step 3] 🤖 Auto-Apply: {len(pending)} jobs queued (24h quota {used_24h}/{Config.MAX_APPLIES_PER_DAY})")

            if pending:
                if not browser_bundle:
                    browser_bundle = get_authenticated_browser(Config.HEADLESS)
                playwright, browser, context, page = browser_bundle
                candidate = {
                    "name": Config.YOUR_NAME,
                    "role": Config.YOUR_ROLE,
                    "skills": Config.YOUR_SKILLS,
                    "exp": Config.YOUR_EXPERIENCE,
                    "relevant_exp": Config.RELEVANT_EXPERIENCE,
                    "mobile": Config.YOUR_MOBILE,
                    "current_ctc": Config.CURRENT_CTC,
                    "expected_ctc": Config.EXPECTED_CTC,
                    "notice_period": Config.NOTICE_PERIOD,
                    "qualification": Config.HIGHEST_QUALIFICATION,
                    "location": Config.CURRENT_LOCATION,
                    "current_location": Config.CURRENT_LOCATION,
                    "offers_in_hand": Config.OFFERS_IN_HAND,
                }
                for i, job in enumerate(pending, 1):
                    print(f"\n[Apply] [{i}/{len(pending)}] {job.get('title')} @ {job.get('company')}")
                    res = auto_apply_to_job(page, job, candidate, Config.OLLAMA_BASE_URL, Config.OLLAMA_MODEL)
                    db.save_application(res)
                    if res["status"] == "session_expired":
                        print(f"[Apply] 🛑 {res['message']}")
                        break
                    if res["status"] == "applied":
                        applied_count += 1
                        print(f"[Apply] ✅ {res['message']}")
                    elif res["status"] == "external_ats":
                        external_count += 1
                        external_links.append(res)
                        print(f"[Apply] 🔗 {res['message']}")
                    else:
                        print(f"[Apply] ⚠️  {res['status']}: {res['message']}")
                    time.sleep(random.uniform(Config.DELAY_BETWEEN_ACTIONS, Config.DELAY_BETWEEN_ACTIONS + 2))

        # ── STEP 4: Extract & Send Recruiter Emails ──────────────
        new_emails = 0
        for j in relevant:
            for em in extract_emails_from_text(j.get("description", "")):
                if db.save_email({"email": em, "company": j.get("company", ""), "title": j.get("title", ""), "description": j.get("description", "")[:1200]}):
                    new_emails += 1
        pending_emails = db.get_pending_emails(Config.EMAIL_COOLDOWN_DAYS)
        verified = []
        for rec in pending_emails[:Config.MAX_EMAILS_PER_DAY]:
            ok, reason = verify_email(rec["email"])
            if ok:
                verified.append(rec)
            else:
                db.mark_email_invalid(rec["email"], reason or "invalid_mx")

        sent_count = 0
        if verified:
            mailer = SMTPHandler()
            resume_file = str(ROOT / Config.RESUME_PATH) if Config.RESUME_PATH else None
            c_info = {
                "name": Config.YOUR_NAME, "role": Config.YOUR_ROLE, "exp": Config.YOUR_EXPERIENCE,
                "skills": Config.YOUR_SKILLS, "location": Config.CURRENT_LOCATION,
                "notice_period": Config.NOTICE_PERIOD, "expected_ctc": Config.EXPECTED_CTC,
            }
            for i, rec in enumerate(verified, 1):
                body = generate_cold_email(rec, c_info, Config.OLLAMA_BASE_URL, Config.OLLAMA_MODEL)
                subj = generate_subject_line(rec.get("description", ""), rec.get("company", ""))
                sres = mailer.send_email(to_email=rec["email"], subject=subj, body=body, attachment_path=resume_file)
                if sres.get("status") == "sent":
                    db.log_sent_email(rec["email"], subj, rec.get("company", ""))
                    sent_count += 1
                if i < len(verified):
                    mailer._human_send_delay()

        elapsed = str(datetime.now() - start_time).split(".")[0]
        print(f"\n[NaukriGulf] 🏁 Done in {elapsed} | Applied: {applied_count} | External ATS: {external_count} | Emails sent: {sent_count}")
        if external_links:
            print("\n🔗 EXTERNAL ATS LINKS:")
            for x in external_links[:10]:
                print(f"  • {x.get('company')} — {x.get('title')}: {x.get('apply_url')}")
        try:
            import importlib.util
            _fu_path = Path(__file__).resolve().parent.parent / "tools" / "follow_up.py"
            _spec = importlib.util.spec_from_file_location("root_follow_up", _fu_path)
            _fu_mod = importlib.util.module_from_spec(_spec)
            _spec.loader.exec_module(_fu_mod)
            _fu_mod.run_followups(dry_run=False, limit=10, sent_collections=["ng_sent_emails"])
        except Exception as fu_err:
            print(f"[Follow-Up] ⚠️ Skipped: {fu_err}")
    finally:
        if browser_bundle:
            try:
                browser_bundle[1].close()
                browser_bundle[0].stop()
            except Exception:
                pass
        db.close()


if __name__ == "__main__":
    run_pipeline()
