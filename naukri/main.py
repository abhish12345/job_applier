"""
naukri/main.py
─────────────────────────────────────────────────────────────────
Naukri AI Job Application Automator
Scrape → Filter → Auto-Apply (Native) + Email Outreach → Send
─────────────────────────────────────────────────────────────────

Pipeline Modes (set NAUKRI_SCRAPE_MODE in .env):
  true  → Scrape Naukri → Filter → Auto-Apply → Extract recruiter emails → Send
  false → Skip scrape   → Load MongoDB backlog → Apply & Email

Usage:
  python naukri/main.py
"""

import sys
import time
import random
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Ensure UTF-8 output to prevent Windows cp1252 charmap encoding errors
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

# ── Path setup (resolve shared modules) ─────────────────────────
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import requests
from naukri.config import NaukriConfig as Config
from naukri.session.session_manager import get_authenticated_browser, is_authenticated, SESSION_FILE
from naukri.database.mongo_handler import NaukriMongoHandler
from naukri.scraper.job_scraper import scrape_naukri_jobs
from naukri.scraper.auto_apply import auto_apply_to_job
from mailer.smtp_handler import SMTPHandler
from mailer.email_verifier import verify_email


def print_banner():
    mode_desc = (
        "🟢 MODE: LIVE SCRAPING & APPLY"
        if Config.SCRAPE_MODE else
        "🟡 MODE: BACKLOG MODE (MongoDB Jobs)"
    )
    print("""
╔══════════════════════════════════════════════════════════╗
║         Naukri AI Job Application Automator              ║
║         Scrape → Filter → Auto-Apply + Email → Send      ║
╚══════════════════════════════════════════════════════════╝
    """)
    print(f"┌{'─' * 53}┐")
    print(f"│  {mode_desc:<51}│")
    if Config.SCRAPE_MODE:
        print(f"│     Scrape Naukri ➜ Auto-Apply ➜ AI Cold Email       │")
    else:
        print(f"│     Skip Scrape ➜ Apply to DB Jobs ➜ AI Email        │")
    print(f"└{'─' * 53}┘")


def print_step(step_num: int, title: str):
    print(f"\n{'=' * 55}")
    print(f"  STEP {step_num}: {title.upper()}")
    print(f"{'=' * 55}")


def check_ollama(base_url: str, model: str) -> bool:
    try:
        r = requests.get(f"{base_url}/api/tags", timeout=5)
        if r.status_code == 200:
            models = [m.get("name", "") for m in r.json().get("models", [])]
            matched = any(model in m for m in models)
            tag = "✅" if matched else "⚠️ "
            print(f"[Init] {tag} Ollama running | Model '{model}' {'available' if matched else 'not found locally'}")
            return True
    except Exception:
        print("[Init] ⚠️  Ollama not reachable — cold emails will use templates")
    return False


def is_job_relevant(job: dict, target_keywords: list[str], max_exp: float) -> bool:
    """Filter by role title keywords, seniority bounds, and maximum experience threshold."""
    title = (job.get("title") or "").strip()
    title_lower = title.lower()
    text = f"{title} {job.get('description', '')}".lower()

    # 1. Word-boundary check for short tokens (e.g. 'ai', 'ml', 'nlp', 'llm')
    matched = any(
        (re.search(r'\b' + re.escape(kw.lower()) + r'\b', text) if len(kw.strip()) <= 4 else kw.lower() in text)
        for kw in target_keywords
    )
    if not matched:
        return False

    # 2. Seniority exclusion when targeting <= 3 years
    if max_exp <= 3.0:
        senior_indicators = [
            "senior", "sr.", "sr ", "lead", "principal", "staff",
            "director", "vp", "head of", "chief", "architect", "manager",
        ]
        junior_indicators = ["junior", "jr", "intern", "associate", "entry", "fresher", "trainee"]
        has_junior = any(re.search(r'\b' + re.escape(ind) + r'\b', title_lower) for ind in junior_indicators)
        has_senior = any(re.search(r'\b' + re.escape(ind) + r'\b', title_lower) for ind in senior_indicators)
        if has_senior and not has_junior:
            return False

    # 3. Experience check
    min_exp = job.get("min_exp", 0.0)
    if min_exp > max_exp:
        return False

    return True


EMAIL_REGEX = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
IGNORE_EMAIL_DOMAINS = {
    "naukri.com", "infoedge.com", "gmail.com", "yahoo.com",
    "example.com", "company.com", "domain.com", "w3.org"
}


def extract_emails_from_text(text: str) -> list[str]:
    raw = EMAIL_REGEX.findall(text)
    clean = []
    for e in raw:
        domain = e.split("@")[-1].lower()
        if domain not in IGNORE_EMAIL_DOMAINS and len(e) < 60:
            clean.append(e.lower())
    return list(set(clean))


def generate_cold_email(job: dict, candidate_info: dict,
                        ollama_base: str, ollama_model: str) -> str:
    """Generate a high-converting cold email pitch for the recruiter."""
    prompt = (
        f"You are {candidate_info['name']}, an {candidate_info['role']} with {candidate_info['exp']} of experience.\n"
        f"Key skills: {candidate_info['skills']}\n"
        "Proven highlights: Built production LLM & RAG pipelines (LangChain, embeddings), fine-tuned PyTorch models, "
        "and deployed scalable FastAPI + Docker services.\n"
        f"Current Location: {candidate_info['location']}\n"
        f"Notice Period: {candidate_info['notice_period']} (Available quickly)\n"
        f"Expected CTC: {candidate_info['expected_ctc']}\n\n"
        f"Write a concise, high-impact cold email to the hiring manager for '{job.get('title')}' at '{job.get('company')}'.\n"
        f"Job description summary: {job.get('description', '')[:300]}\n\n"
        "Requirements:\n"
        "- Max 100-120 words. Direct and specific to their tech stack.\n"
        "- Emphasize production AI/ML delivery, quick availability, and ask for a brief 15-minute intro call.\n"
        "- Mention that resume is attached.\n"
        "- Professional sign-off with candidate name and mobile number.\n"
        "Return ONLY the email body. No subject line."
    )
    try:
        resp = requests.post(
            f"{ollama_base}/api/generate",
            json={"model": ollama_model, "prompt": prompt, "stream": False,
                  "options": {"num_predict": 200}},
            timeout=25,
        )
        body = (resp.json().get("response") or "").strip()
        if body:
            return body
    except Exception:
        pass

    # Fallback template
    return (
        f"Dear Hiring Team,\n\n"
        f"I am writing to express my strong interest in the {job.get('title', 'AI/ML')} role at {job.get('company', 'your company')}. "
        f"With {candidate_info['exp']} of hands-on experience in building machine learning pipelines, fine-tuning LLMs, and scalable deployment, "
        f"I can immediately contribute to your team's initiatives.\n\n"
        f"I am currently based in {candidate_info['location']} and can join {candidate_info['notice_period']}. "
        f"My updated resume is attached for your review. I look forward to connecting.\n\n"
        f"Best regards,\n"
        f"{candidate_info['name']}\n"
        f"Mobile: {candidate_info['mobile']}\n"
        f"LinkedIn: {candidate_info['linkedin']}"
    )


def run_pipeline():
    start_time = datetime.now(timezone.utc)
    print_banner()
    Config.display()

    if not SESSION_FILE.exists():
        print("\n" + "!" * 58)
        print("⚠️  NOTICE: No saved Naukri session cookies found!")
        print("   Naukri.com requires an active session cookie to bypass")
        print("   Akamai bot protection and submit 1-click applications.")
        print("   If you haven't logged in yet, run:")
        print("   👉 python naukri/tools/save_session.py")
        print("!" * 58 + "\n")

    check_ollama(Config.OLLAMA_BASE_URL, Config.OLLAMA_MODEL)

    print("\n[Init] Connecting to MongoDB...")
    db = NaukriMongoHandler(
        Config.MONGO_URI, Config.MONGO_DB,
        Config.NAUKRI_JOBS_COLLECTION, Config.NAUKRI_APPLIED_COLLECTION,
        Config.NAUKRI_EMAILS_COLLECTION, Config.NAUKRI_SENT_COLLECTION,
    )

    scraped_jobs = []
    apply_results = []
    applied_count = 0
    external_count = 0
    emails_sent_count = 0

    # Candidate profile dictionary
    candidate_data = {
        "name":                  Config.YOUR_NAME,
        "first_name":            Config.YOUR_NAME.split()[0] if Config.YOUR_NAME else "Abhishek",
        "last_name":             Config.YOUR_NAME.split()[-1] if len(Config.YOUR_NAME.split()) > 1 else "Kumar",
        "email":                 getattr(Config, "SMTP_EMAIL", ""),
        "alternate_email":       getattr(Config, "YOUR_ALTERNATE_EMAIL", ""),
        "mobile":                Config.YOUR_MOBILE,
        "phone":                 Config.YOUR_MOBILE,
        "alternate_mobile":      getattr(Config, "YOUR_ALTERNATE_MOBILE", ""),
        "alternate_phone":       getattr(Config, "YOUR_ALTERNATE_MOBILE", ""),
        "role":                  Config.YOUR_ROLE,
        "skills":                Config.YOUR_SKILLS,
        "exp":                   Config.YOUR_EXPERIENCE,
        "relevant_exp":          Config.RELEVANT_EXPERIENCE,
        "linkedin":              Config.YOUR_LINKEDIN,
        "github":                Config.YOUR_GITHUB,
        "portfolio":             Config.YOUR_PORTFOLIO,
        "current_ctc":           Config.CURRENT_CTC,
        "expected_ctc":          Config.EXPECTED_CTC,
        "notice_period":         Config.NOTICE_PERIOD,
        "highest_qualification": Config.HIGHEST_QUALIFICATION,
        "current_location":      Config.CURRENT_LOCATION,
        "location":              Config.CURRENT_LOCATION,
        "offers_in_hand":        Config.OFFERS_IN_HAND,
    }

    # ── STEP 1: Job Discovery ────────────────────────────────────
    if Config.SCRAPE_MODE:
        print_step(1, "SCRAPE JOBS FROM NAUKRI.COM")
        playwright, browser, context, page = get_authenticated_browser(headless=Config.HEADLESS)
        try:
            scraped_jobs = scrape_naukri_jobs(
                page,
                keywords=Config.KEYWORDS,
                locations=Config.LOCATIONS,
                max_target_exp=Config.MAX_TARGET_EXPERIENCE,
                freshness_days=Config.FRESHNESS_DAYS,
                max_per_keyword=Config.MAX_POSTS_PER_KEYWORD,
                pages_per_search=Config.PAGES_PER_SEARCH,
            )
            # Filter before saving so >3y / senior / irrelevant jobs don't clutter naukri_scraped_jobs
            new_saved = 0
            filtered_out = 0
            for j in scraped_jobs:
                if is_job_relevant(j, Config.TARGET_ROLE_KEYWORDS, Config.MAX_TARGET_EXPERIENCE):
                    if db.save_job(j):
                        new_saved += 1
                    if j.get("is_already_applied"):
                        db.save_application({
                            "job_id": j.get("job_id"),
                            "title": j.get("title"),
                            "company": j.get("company"),
                            "status": "already_applied",
                            "message": "Detected as already applied on Naukri search card",
                        })
                else:
                    filtered_out += 1
            print(
                f"[Pipeline] 💾 {new_saved} new relevant jobs saved to MongoDB "
                f"(out of {len(scraped_jobs)} scraped, {filtered_out} filtered out)"
            )
        finally:
            browser.close()
            playwright.stop()
    else:
        print_step(1, "LOAD JOBS FROM MONGODB (SCRAPING SKIPPED)")
        print("[Pipeline] ⏭️  NAUKRI_SCRAPE_MODE=false — Skipping web scrape")
        scraped_jobs = list(db.jobs.find())
        print(f"[Pipeline] 📂 Loaded {len(scraped_jobs)} existing jobs from MongoDB backlog")

    # ── STEP 2: Filter by Relevancy & Experience + Cleanup ──────
    print_step(2, "FILTER BY RELEVANCY & EXPERIENCE")
    relevant = []
    skipped = 0
    rejected_ids: list[str] = []
    for j in scraped_jobs:
        if is_job_relevant(j, Config.TARGET_ROLE_KEYWORDS, Config.MAX_TARGET_EXPERIENCE):
            relevant.append(j)
        else:
            skipped += 1
            if j.get("job_id"):
                rejected_ids.append(j["job_id"])

    if Config.SCRAPE_MODE:
        rejected_ids.extend(
            doc["job_id"]
            for doc in db.jobs.find({})
            if doc.get("job_id")
            and not is_job_relevant(doc, Config.TARGET_ROLE_KEYWORDS, Config.MAX_TARGET_EXPERIENCE)
        )
    cleaned_count = db.clean_irrelevant_jobs(rejected_ids)
    if cleaned_count:
        print(f"[Filter] 🧹 Cleaned {cleaned_count} irrelevant/over-experience jobs from naukri_scraped_jobs")

    applied_cutoff = datetime.now(timezone.utc) - timedelta(days=Config.APPLY_COOLDOWN_DAYS)
    already_handled_ids = set(
        d["job_id"] for d in db.applied.find(
            {
                "status": {"$in": ["applied", "already_applied", "external_ats", "closed", "ineligible"]},
                "applied_at": {"$gte": applied_cutoff}
            },
            {"job_id": 1}
        )
    )

    relevant_ids = {j.get("job_id") for j in relevant}
    already_done = len(relevant_ids.intersection(already_handled_ids))
    pending_new  = len(relevant) - already_done

    print(f"[Filter] 🎯 {len(relevant)} jobs match your profile keywords ({skipped} skipped)")
    print(f"[Filter] 📊 Breakdown: {already_done} already handled | {pending_new} pending new application")

    # ── STEP 3: Auto-Apply (Native Naukri) ────────────────────────
    if Config.AUTO_APPLY and relevant:
        print_step(3, f"AUTO-APPLY TO NAUKRI JOBS (max {Config.MAX_APPLIES_PER_DAY}/24h)")
        applied_24h = db.get_applies_last_24h()
        remaining_quota = max(0, Config.MAX_APPLIES_PER_DAY - applied_24h)
        if remaining_quota == 0:
            print(f"[Apply] 🛑 24-hour daily quota reached ({applied_24h}/{Config.MAX_APPLIES_PER_DAY}) — skipping auto-apply")
            pending = []
        else:
            jobs_to_apply = db.get_jobs_not_applied(Config.APPLY_COOLDOWN_DAYS)
            pending = [j for j in jobs_to_apply
                       if j.get("job_id") in relevant_ids][:remaining_quota]
            print(f"[Apply] 📊 24h Quota: {applied_24h}/{Config.MAX_APPLIES_PER_DAY} used ({remaining_quota} remaining)")

        limit_reached_flag = False
        if pending:
            print(f"[Apply] 📋 {len(pending)} jobs queued for application (out of {pending_new} remaining)")
            p2, browser2, context2, page2 = get_authenticated_browser(headless=Config.HEADLESS)
            try:
                for i, job in enumerate(pending, 1):
                    try:
                        title_clean   = job.get("title", "")
                        company_clean = job.get("company", "")
                        print(f"\n[Apply] [{i}/{len(pending)}] {title_clean} @ {company_clean}")
                        result = auto_apply_to_job(
                            page2, job, candidate_data,
                            ollama_base=Config.OLLAMA_BASE_URL,
                            ollama_model=Config.OLLAMA_MODEL
                        )
                        db.save_application(result)

                        # Update job description and save any recruiter emails found on the page
                        if result.get("description"):
                            db.jobs.update_one({"job_id": job.get("job_id")}, {"$set": {"description": result["description"]}})
                        for em in result.get("emails", []):
                            rec = {
                                "email":   em,
                                "company": company_clean,
                                "title":   title_clean,
                                "source":  "naukri_job_page",
                            }
                            if db.save_email(rec):
                                print(f"[Apply] 📧 Discovered recruiter email: {em}")

                        status = result.get("status", "")
                        msg = result.get("message", "")
                        is_limit = (
                            status in ("limit_reached", "limit_exceeded")
                            or "limit" in status.lower()
                            or any(w in msg.lower() for w in [
                                "limit reached", "limit exceed", "daily limit", "quota exhaust",
                                "quota exceed", "quota is expired", "quota expired", "daily quota",
                                "maximum application limit", "form fill limit"
                            ])
                        )

                        if status == "applied":
                            print(f"[Apply] ✅ Applied: {msg}")
                            applied_count += 1
                        elif status == "external_ats":
                            print(f"[Apply] 🔗 External ATS → {msg[:80]}")
                            external_count += 1
                        elif is_limit:
                            print(f"\n[Apply] 🛑 APPLICATION / FORM FILL LIMIT REACHED: {msg}")
                            print("[Apply] Daily application / form fill limit exceeded on Naukri. Stopping apply batch.")
                            limit_reached_flag = True
                            apply_results.append(result)
                            break
                        elif status == "already_applied":
                            print(f"[Apply] ⏭️  Already applied — skipping")
                        elif status == "closed":
                            print(f"[Apply] 🔒 Job Closed — {msg}")
                        else:
                            print(f"[Apply] ❌ Failed: {msg}")

                        apply_results.append(result)
                    except Exception as loop_err:
                        print(f"[Apply] ⚠️  Error on job {i}: {loop_err}")

                    time.sleep(random.uniform(Config.DELAY_BETWEEN_ACTIONS,
                                             Config.DELAY_BETWEEN_ACTIONS + 2))
            finally:
                browser2.close()
                p2.stop()

            print(f"\n[Apply] 🏁 Applied: {applied_count} | External ATS: {external_count}")

            if limit_reached_flag:
                elapsed = str(datetime.now(timezone.utc) - start_time).split(".")[0]
                print("\n" + "=" * 60)
                print("🛑 NAUKRI PIPELINE STOPPED: Daily apply / form fill limit exceeded")
                print("=" * 60)
                print(f"  Applied before limit : {applied_count}")
                print(f"  External ATS         : {external_count}")
                print(f"  Time Elapsed         : {elapsed}")
                print("  Daily limit exceeded on Naukri. Halting entire pipeline.")
                print("  Please resume tomorrow after Naukri resets your daily quota.")
                print("=" * 60)
                db.close()
                return
        else:
            print("[Apply] ✅ All relevant jobs already applied or on cooldown!")
    elif not Config.AUTO_APPLY:
        print("\n[Apply] ⏭️  NAUKRI_AUTO_APPLY=false — Skipping native apply step")

    # ── STEP 4: Extract Recruiter Emails from Descriptions ────────
    print_step(4, "EXTRACT RECRUITER EMAILS FROM JOB DESCRIPTIONS")
    email_records_new = 0
    for job in relevant:
        desc = job.get("description", "")
        if not desc:
            continue
        emails_found = extract_emails_from_text(desc)
        for em in emails_found:
            rec = {
                "email":   em,
                "company": job.get("company", ""),
                "title":   job.get("title", ""),
                "source":  "naukri_description",
            }
            if db.save_email(rec):
                email_records_new += 1

    print(f"[Pipeline] 💾 {email_records_new} new recruiter emails saved to MongoDB")

    # ── STEP 5: Verify Recipient Emails (DNS & MX) ────────────────
    print_step(5, "VERIFY RECIPIENT EMAILS (DNS & MX RECORDS)")
    pending_emails = db.get_pending_emails(Config.EMAIL_COOLDOWN_DAYS)
    verified_emails = []

    for item in pending_emails[:Config.MAX_EMAILS_PER_DAY]:
        em = item.get("email")
        ok, reason = verify_email(em) if em else (False, "empty")
        if ok:
            verified_emails.append(item)
            print(f"[Verifier] ✅ {em} → MX valid")
        else:
            if em:
                db.mark_email_invalid(em, reason or "invalid_mx")
            print(f"[Verifier] ❌ {em} → {reason or 'MX not found'} — skipped")

    print(f"[Pipeline] 🎯 {len(verified_emails)} verified emails ready to send")

    # ── STEP 6: Generate Emails with Ollama & Dispatch ────────────
    if verified_emails and Config.SMTP_EMAIL and Config.SMTP_PASSWORD:
        print_step(6, f"GENERATE EMAILS WITH OLLAMA & SEND ({len(verified_emails)} recipients)")
        mailer = SMTPHandler()
        for idx, item in enumerate(verified_emails, 1):
            recipient = item["email"]
            company   = item.get("company", "your company")
            role      = item.get("title", "AI/ML Engineer")
            print(f"\n[Email] [{idx}/{len(verified_emails)}] Composing for {recipient} ({company})...")

            body = generate_cold_email(
                {"title": role, "company": company, "description": ""},
                candidate_data, Config.OLLAMA_BASE_URL, Config.OLLAMA_MODEL
            )

            subject = f"Application: {role} - {Config.YOUR_NAME} (Immediate Joiner)"
            res = mailer.send_email(
                to_email=recipient,
                subject=subject,
                body=body,
                attachment_path=Config.RESUME_PATH,
                company_name=company,
            )
            sent_ok = res.get("status") == "sent" if isinstance(res, dict) else bool(res)

            if sent_ok:
                db.log_sent_email(recipient, subject, company)
                emails_sent_count += 1
                print(f"[Email] ✉️  Dispatched to {recipient}")
            else:
                err = res.get("error") if isinstance(res, dict) else "unknown"
                if err and any(k in err.lower() for k in ("refused", "invalid", "550", "not exist")):
                    db.mark_email_invalid(recipient, err[:100])
                print(f"[Email] ❌ Failed to dispatch to {recipient}: {err}")

            time.sleep(random.uniform(Config.DELAY_BETWEEN_ACTIONS,
                                     Config.DELAY_BETWEEN_ACTIONS + 2))

    # ── Summary ──────────────────────────────────────────────────
    elapsed = str(datetime.now(timezone.utc) - start_time).split(".")[0]
    print("\n" + "=" * 55)
    print("  ✅ NAUKRI PIPELINE COMPLETE")
    print("=" * 55)
    print(f"  Jobs Scraped     : {len(scraped_jobs)}")
    print(f"  Native Applied   : {applied_count}")
    print(f"  External ATS     : {external_count}")
    print(f"  Emails Sent      : {emails_sent_count}")
    print(f"  Time Elapsed     : {elapsed}")
    print("─" * 37)
    print(f"  DB: Total Jobs   : {db.jobs.count_documents({})}")
    print(f"  DB: Total Applied: {db.applied.count_documents({})}")
    print(f"  DB: Emails Found : {db.emails.count_documents({})}")
    print(f"  DB: Emails Sent  : {db.sent.count_documents({})}")
    print("=" * 55)

    # Auto-send Day-4..14 follow-ups for Naukri contacts
    try:
        import importlib.util
        _fu_path = Path(__file__).resolve().parent.parent / "tools" / "follow_up.py"
        _spec = importlib.util.spec_from_file_location("root_follow_up", _fu_path)
        _fu_mod = importlib.util.module_from_spec(_spec)
        _spec.loader.exec_module(_fu_mod)
        _fu_mod.run_followups(dry_run=False, limit=10, sent_collections=["naukri_sent_emails"])
    except Exception as fu_err:
        print(f"[Follow-Up] ⚠️ Skipped: {fu_err}")

    # Auto-bump Naukri profile freshness so recruiters see the profile as updated today
    try:
        from naukri.tools.refresh_profile import refresh_naukri_profile
        refresh_naukri_profile()
    except Exception as rf_err:
        print(f"[Naukri Refresh] ⚠️ Skipped: {rf_err}")


if __name__ == "__main__":
    run_pipeline()
