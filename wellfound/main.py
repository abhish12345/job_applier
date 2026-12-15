"""
wellfound/main.py
─────────────────────────────────────────────────────────────────
Wellfound Job Application Automator
Scrape → Filter → Auto-Apply (native) + Email (from descriptions)
─────────────────────────────────────────────────────────────────

Pipeline Modes (set WF_SCRAPE_MODE in .env):
  true  → Scrape Wellfound → Filter → Auto-Apply → Extract emails → Send
  false → Skip scrape     → Load MongoDB backlog → AI email → Send

Usage:
  cd wellfound
  python main.py
"""

import sys
import os
import re
import time
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Ensure UTF-8 output to prevent Windows cp1252 charmap encoding errors
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# ── Path setup (resolve shared modules) ─────────────────────────
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from wellfound.config import WellfoundConfig as Config
from wellfound.session.session_manager import get_authenticated_browser, _do_login, _save_cookies
from wellfound.scraper.job_scraper import scrape_wellfound_jobs, _parse_experience
from wellfound.scraper.auto_apply import auto_apply_to_job
from wellfound.database.mongo_handler import WellfoundMongoHandler

# Reuse shared AI + mailer modules
from ai.ollama_handler import (
    generate_email_body,
    generate_subject_line,
    check_ollama_status,
    warmup_ollama,
)
from mailer.smtp_handler import SMTPHandler
from mailer.email_verifier import verify_email


# ── Helpers ──────────────────────────────────────────────────────
def print_banner():
    print("""
╔══════════════════════════════════════════════════════════╗
║        Wellfound AI Job Application Automator            ║
║        Scrape → Filter → Auto-Apply + Email → Send       ║
╚══════════════════════════════════════════════════════════╝
    """)


def print_step(n: int, label: str):
    print(f"\n{'=' * 55}")
    print(f"  STEP {n}: {label}")
    print(f"{'=' * 55}")


def print_mode_banner(scrape_mode: bool):
    if scrape_mode:
        print("┌─────────────────────────────────────────────────────┐")
        print("│  🟢 MODE: FULL PIPELINE                             │")
        print("│     Scrape ➜ Filter ➜ Auto-Apply ➜ AI Email         │")
        print("└─────────────────────────────────────────────────────┘")
    else:
        print("┌─────────────────────────────────────────────────────┐")
        print("│  🟡 MODE: BACKLOG MODE (MongoDB Jobs)               │")
        print("│     Skip Scrape ➜ Apply to Saved Jobs ➜ AI Email    │")
        print("└─────────────────────────────────────────────────────┘")


def is_job_relevant(job: dict) -> tuple[bool, str]:
    """
    Filter job by keyword relevance and experience range.
    Returns (is_relevant, reason).
    """
    title = (job.get("title") or "").strip()
    desc = (job.get("description") or "").strip()
    title_lower = title.lower()
    desc_snippet = desc[:2000].lower()
    full_text = f"{title} {desc}".lower()

    # 1. Title relevance guard (prevent non-engineering roles on broad slugs)
    non_target_titles = [
        "account executive", "campus ambassador", "sales", "business development",
        "recruiter", "talent acquisition", "marketing", "product support",
        "technical support", "customer support", "customer success",
        "human resources", "finance", "accounting", "legal",
    ]
    core_eng_title_terms = [
        "engineer", "developer", "scientist", "analyst", "researcher",
        "ml", "ai", "python", "data", "deep learning", "nlp", "llm",
        "computer vision", "intern", "architect", "devops",
    ]
    has_core_title = any(
        (re.search(r'\b' + re.escape(t) + r'\b', title_lower) if len(t) <= 4 else t in title_lower)
        for t in core_eng_title_terms
    )
    if any(nt in title_lower for nt in non_target_titles) or not has_core_title:
        return False, f"Non-engineering/non-target title: '{title}'"

    # 2. Target keyword check (use word boundaries for short tokens like 'ai', 'ml', 'nlp', 'llm')
    matched = [
        kw for kw in Config.TARGET_ROLE_KEYWORDS
        if (
            re.search(r'\b' + re.escape(kw.lower()) + r'\b', full_text)
            if len(kw.strip()) <= 4
            else kw.lower() in full_text
        )
    ]
    if not matched:
        return False, "No target keywords matched"

    # 3. Pre-apply description eligibility guard (skip US-citizen / clearance / no-sponsorship postings early)
    desc_lower = desc.lower()
    hard_ineligible_patterns = [
        r"\b(?:u\.?s\.?|united states)\s+citizens?\s+only\b",
        r"\bmust be a\s+(?:u\.?s\.?|united states)\s+citizen\b",
        r"\b(?:active\s+)?(?:top secret|ts/sci|dod|secret)\s+(?:security\s+)?clearance\s+(?:is\s+)?(?:required|needed)\b",
        r"\bsecurity clearance\s+(?:is\s+)?required\b",
        r"\bpolygraph\b",
        r"\bdoes not\s+(?:offer|provide|support)\s+(?:visa\s+)?sponsorship\b",
        r"\bunable to\s+(?:offer|provide|sponsor)\s+(?:visa|sponsorship)\b",
        r"\bcannot\s+(?:offer|provide|sponsor)\s+(?:visa|sponsorship)\b",
        r"\bno\s+visa\s+sponsorship\b",
        r"\bauthorized to work in the (?:u\.?s\.?|united states|uk|canada)\s+without\s+(?:visa\s+)?sponsorship\b",
    ]
    for pat in hard_ineligible_patterns:
        m_block = re.search(pat, desc_lower)
        if m_block:
            return False, f"Pre-filtered ineligible clause: '{m_block.group(0)}'"

    # 2. Seniority exclusion check (when candidate targets <= 3 years)
    if Config.MAX_TARGET_EXPERIENCE <= 3.0:
        senior_indicators = [
            "senior", "sr.", "sr ", "lead", "principal", "staff",
            "director", "vp", "head of", "chief", "architect", "manager",
            "founding", "experienced"
        ]
        junior_indicators = ["junior", "jr", "intern", "associate", "entry", "fresher", "new grad", "trainee"]

        has_junior = any(
            re.search(r'\b' + re.escape(ind) + r'\b', title_lower)
            for ind in junior_indicators
        )
        has_senior_title = any(
            re.search(r'\b' + re.escape(ind) + r'\b', title_lower)
            for ind in senior_indicators
        )
        if has_senior_title and not has_junior:
            return False, f"Senior role title excluded for {Config.MIN_TARGET_EXPERIENCE:.0f}-{Config.MAX_TARGET_EXPERIENCE:.0f}y: '{title}'"

        # Check description opening for senior role declarations
        desc_senior_patterns = [
            r'(?:looking for|seeking|hiring|need|want)\s+(?:an?\s+)?(?:senior|sr\.?|lead|principal|staff|founding|experienced)\s+(?:[\w\s]{0,25})?(?:engineer|developer|scientist)',
            r'(?:as\s+(?:our|a)\s+)(?:senior|sr\.?|lead|principal|staff|founding)\s+(?:[\w\s]{0,25})?(?:engineer|developer|scientist)',
            r'(?:role|position|level)\s*(?::|\bis\b)\s*(?:senior|sr\.?|lead|principal|staff|mid-senior)',
            r'\bsenior-level\b',
            r'\bmid-to-senior\b',
            r'\bmid-senior\b',
        ]
        for pat in desc_senior_patterns:
            m = re.search(pat, desc_snippet)
            if m and not has_junior:
                return False, f"Senior declaration in description: '{m.group(0)}'"

    # 3. Experience check
    min_exp_raw = job.get("min_exp")
    max_exp_raw = job.get("max_exp")
    try:
        min_exp = float(min_exp_raw) if min_exp_raw is not None else 0.0
    except (ValueError, TypeError):
        min_exp = 0.0
    try:
        max_exp = float(max_exp_raw) if max_exp_raw is not None else 99.0
    except (ValueError, TypeError):
        max_exp = 99.0

    # Always parse description experience to catch requirements that GraphQL omitted or defaulted to 0
    parsed_min, parsed_max = _parse_experience(f"{title}\n{desc}")
    if parsed_min > 0.0:
        min_exp = max(min_exp, parsed_min)
    if parsed_max < 99.0:
        max_exp = min(max_exp, parsed_max)

    if min_exp > Config.MAX_TARGET_EXPERIENCE:
        return False, f"Min exp {min_exp:.0f}y > target max {Config.MAX_TARGET_EXPERIENCE:.0f}y"

    if max_exp < Config.MIN_TARGET_EXPERIENCE:
        return False, f"Max exp {max_exp:.0f}y < target min {Config.MIN_TARGET_EXPERIENCE:.0f}y"

    # 4. Freshness check (when live_at timestamp is available)
    if Config.FRESHNESS_DAYS > 0:
        live_at = float(job.get("live_at") or 0.0)
        if live_at > 0.0:
            age_days = (time.time() - live_at) / 86400.0
            if age_days > Config.FRESHNESS_DAYS:
                return False, f"Stale posting ({age_days:.0f}d > {Config.FRESHNESS_DAYS}d)"

    return True, f"Matched: {matched[:3]}"


# ── Main Pipeline ─────────────────────────────────────────────────
def run_pipeline():
    print_banner()
    print_mode_banner(Config.SCRAPE_MODE)
    start_time = datetime.now()

    # Validate config
    Config.display()
    if not Config.validate():
        print("\n[Pipeline] ❌ Fix config errors above and retry.")
        return

    # Ollama check
    print("\n[Init] Checking Ollama status...")
    ollama = check_ollama_status()
    if not ollama["running"]:
        print(f"[Init] ❌ Ollama not reachable at {Config.OLLAMA_BASE_URL}")
        return
    if not ollama["model_available"]:
        print(f"[Init] ❌ Model '{Config.OLLAMA_MODEL}' not found in Ollama")
        return
    print(f"[Init] ✅ Ollama running | Model '{Config.OLLAMA_MODEL}' available")
    if warmup_ollama(Config.OLLAMA_BASE_URL, Config.OLLAMA_MODEL):
        print(f"[Init] 🔥 Warmed up '{Config.OLLAMA_MODEL}' in memory")

    # MongoDB
    print("\n[Init] Connecting to MongoDB...")
    db = WellfoundMongoHandler(
        uri=Config.MONGO_URI,
        db_name=Config.MONGO_DB,
        jobs_col=Config.WF_JOBS_COLLECTION,
        applied_col=Config.WF_APPLIED_COLLECTION,
        emails_col=Config.WF_EMAILS_COLLECTION,
        sent_col=Config.WF_SENT_COLLECTION,
    )
    db.clean_false_already_applied()

    all_jobs:    list[dict] = []
    apply_results: list[dict] = []

    browser_bundle = None
    try:
        # ── STEP 1: Job Discovery (Scrape or Load from MongoDB) ───────
        if Config.SCRAPE_MODE:
            print_step(1, "SCRAPE WELLFOUND JOB LISTINGS")
            browser_bundle = get_authenticated_browser(
                Config.EMAIL, Config.PASSWORD, Config.HEADLESS
            )
            playwright, browser, context, page = browser_bundle
            all_jobs = scrape_wellfound_jobs(
                page,
                role_slugs=Config.ROLE_SLUGS,
                location_slug=Config.LOCATION_SLUG,
            )

            if not all_jobs:
                print("[Pipeline] ⚠️  No jobs scraped — falling back to MongoDB backlog...")
                all_jobs = list(db.jobs.find({}))
            else:
                # Filter before saving so >3y / senior / ineligible jobs don't clutter wf_scraped_jobs
                eligible_scraped = [j for j in all_jobs if is_job_relevant(j)[0]]
                new_jobs = sum(1 for j in eligible_scraped if db.save_job(j))
                filtered_out = len(all_jobs) - len(eligible_scraped)
                print(
                    f"[Pipeline] 💾 {new_jobs} new relevant jobs saved "
                    f"({len(eligible_scraped) - new_jobs} duplicates, {filtered_out} filtered out)"
                )
        else:
            print_step(1, "LOAD JOBS FROM MONGODB (SCRAPING SKIPPED)")
            print("\n[Pipeline] ⏭️  WF_SCRAPE_MODE=false — Skipping web scrape")
            all_jobs = list(db.jobs.find({}))
            print(f"[Pipeline] 📂 Loaded {len(all_jobs)} existing jobs from MongoDB backlog")

        if not all_jobs:
            print("[Pipeline] ⚠️  No jobs found in MongoDB backlog. Set WF_SCRAPE_MODE=true to scrape new jobs.")
            db.close()
            return

        # ── STEP 2: Relevance Filter & Collection Cleanup ───────
        print_step(2, "FILTER BY RELEVANCY & EXPERIENCE")
        relevant, skipped = [], 0
        rejected_ids: list[str] = []
        for j in all_jobs:
            ok, reason = is_job_relevant(j)
            if ok:
                relevant.append(j)
            else:
                skipped += 1
                if j.get("job_id"):
                    rejected_ids.append(j["job_id"])

        # Also clean any legacy unapplied irrelevant jobs already sitting in wf_scraped_jobs
        if Config.SCRAPE_MODE:
            rejected_ids.extend(
                doc["job_id"]
                for doc in db.jobs.find({})
                if doc.get("job_id") and not is_job_relevant(doc)[0]
            )
        cleaned_count = db.clean_irrelevant_jobs(rejected_ids)
        if cleaned_count:
            print(f"[Filter] 🧹 Cleaned {cleaned_count} irrelevant/over-experience jobs from wf_scraped_jobs")

        # Check already-applied status for clarity
        applied_cutoff = datetime.now(timezone.utc) - timedelta(days=Config.APPLY_COOLDOWN_DAYS)
        already_applied_ids = set(
            d["job_id"] for d in db.applied.find(
                {
                    "status": {"$in": ["applied", "already_applied", "external_ats", "closed", "ineligible"]},
                    "applied_at": {"$gte": applied_cutoff}
                },
                {"job_id": 1}
            )
        )
        relevant_ids = {j.get("job_id") for j in relevant}
        already_done = len(relevant_ids.intersection(already_applied_ids))
        pending_new  = len(relevant) - already_done

        print(f"[Filter] 🎯 {len(relevant)} jobs match your profile & {Config.MIN_TARGET_EXPERIENCE:.0f}-{Config.MAX_TARGET_EXPERIENCE:.0f}y experience range ({skipped} skipped)")
        print(f"[Filter] 📊 Breakdown: {already_done} already handled | {pending_new} pending new application")

        # ── STEP 3: Auto-Apply (native Wellfound) ────────────────
        if Config.AUTO_APPLY and relevant:
            print_step(3, f"AUTO-APPLY TO WELLFOUND JOBS (max {Config.MAX_APPLIES_PER_DAY}/24h)")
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

            if pending:
                print(f"[Apply] 📋 {len(pending)} jobs queued for application (out of {pending_new} remaining)")
                if not browser_bundle:
                    browser_bundle = get_authenticated_browser(
                        Config.EMAIL, Config.PASSWORD, Config.HEADLESS
                    )
                playwright, browser, context, page = browser_bundle
                def _run_apply(target_job: dict) -> dict:
                    return auto_apply_to_job(
                        page, target_job,
                        Config.YOUR_NAME, Config.YOUR_ROLE,
                        Config.YOUR_SKILLS, Config.YOUR_EXPERIENCE,
                        Config.OLLAMA_BASE_URL, Config.OLLAMA_MODEL,
                        Config.APPLY_NOTE_MAX_WORDS,
                        your_mobile=Config.YOUR_MOBILE,
                        your_email=Config.SMTP_EMAIL,
                        your_alternate_email=Config.YOUR_ALTERNATE_EMAIL,
                        your_alternate_mobile=Config.YOUR_ALTERNATE_MOBILE,
                        your_linkedin=Config.YOUR_LINKEDIN,
                        your_github=Config.YOUR_GITHUB,
                        your_portfolio=Config.YOUR_PORTFOLIO,
                        current_ctc=Config.CURRENT_CTC,
                        expected_ctc=Config.EXPECTED_CTC,
                        notice_period=Config.NOTICE_PERIOD,
                        highest_qualification=Config.HIGHEST_QUALIFICATION,
                        current_location=Config.CURRENT_LOCATION,
                        offers_in_hand=Config.OFFERS_IN_HAND,
                        relevant_experience=Config.RELEVANT_EXPERIENCE,
                        max_post_age_days=Config.FRESHNESS_DAYS,
                    )

                applied_count, external_count, ineligible_count = 0, 0, 0
                for i, job in enumerate(pending, 1):
                    try:
                        title_clean   = job.get("title", "")
                        company_clean = job.get("company", "")
                        print(f"[Apply] [{i}/{len(pending)}] {title_clean} @ {company_clean}")
                        result = _run_apply(job)
                        if result["status"] == "session_expired":
                            print("[Apply] ⚠️  Session expired mid-run — attempting re-login...")
                            if _do_login(page, Config.EMAIL, Config.PASSWORD):
                                _save_cookies(context)
                                result = _run_apply(job)
                            if result["status"] == "session_expired":
                                print("[Apply] 🛑 Could not restore session — halting auto-apply safely (remaining jobs stay queued)")
                                break

                        db.save_application(result)

                        if result["status"] == "applied":
                            print(f"[Apply] ✅ Applied: {result['message']}")
                            applied_count += 1
                        elif result["status"] == "external_ats":
                            print(f"[Apply] 🔗 External ATS → {result['message'][:80]}")
                            external_count += 1
                        elif result["status"] == "ineligible":
                            print(f"[Apply] 🚫 Ineligible — {result['message'][:80]}")
                            ineligible_count += 1
                        elif result["status"] == "already_applied":
                            print(f"[Apply] ⏭️  Already applied — skipping")
                        elif result["status"] == "closed":
                            print(f"[Apply] 🔒 Job Closed — {result['message']}")
                        else:
                            print(f"[Apply] ❌ Failed: {result['message']}")

                        apply_results.append(result)
                    except Exception as loop_err:
                        print(f"[Apply] ⚠️  Error on job {i}: {loop_err}")

                    time.sleep(random.uniform(Config.DELAY_BETWEEN_ACTIONS,
                                             Config.DELAY_BETWEEN_ACTIONS + 2))

                print(f"\n[Apply] 🏁 Applied: {applied_count} | External ATS: {external_count} | Ineligible: {ineligible_count}")
            else:
                print("[Apply] ✅ All relevant jobs already applied or on cooldown!")
        elif not Config.AUTO_APPLY:
            print("\n[Apply] ⏭️  WF_AUTO_APPLY=false — Skipping native apply step")
    finally:
        if browser_bundle:
            try:
                browser_bundle[1].close()
                browser_bundle[0].stop()
            except Exception:
                pass

    # ── STEP 4: Extract Emails from Descriptions ─────────────
    print_step(4, "EXTRACT RECRUITER EMAILS FROM JOB DESCRIPTIONS")
    email_records_new = 0
    for job in relevant:
        for em in job.get("emails", []):
            record = {
                "email":       em,
                "company":     job.get("company", ""),
                "job_title":   job.get("title", ""),
                "post_text":   job.get("description", "")[:1500],
                "source":      "wellfound",
                "apply_url":   job.get("apply_url", ""),
            }
            if db.save_email(record):
                email_records_new += 1
    print(f"[Pipeline] 💾 {email_records_new} new recruiter emails saved to MongoDB")

    # ── STEP 5: DNS Verify Emails ─────────────────────────────────
    print_step(5, "VERIFY RECIPIENT EMAILS (DNS & MX RECORDS)")
    pending_emails = db.get_pending_emails(Config.EMAIL_COOLDOWN_DAYS)

    if not pending_emails:
        print(f"[Pipeline] ✅ No new emails to send (all on {Config.EMAIL_COOLDOWN_DAYS}-day cooldown)")
        _print_summary(start_time, all_jobs, apply_results, [], 0, db)
        db.close()
        return

    verified = []
    for rec in pending_emails:
        em = rec.get("email", "")
        ok, reason = verify_email(em)
        if ok:
            print(f"[Verifier] ✅ {em} → Active Mail Server confirmed")
            verified.append(rec)
        else:
            if em:
                db.mark_email_invalid(em, reason or "invalid_mx")
            print(f"[Verifier] ❌ {em} → {reason or 'MX not found'} — skipped")

    print(f"[Pipeline] 🎯 {len(verified)} verified emails ready to send")

    # ── STEP 6: AI Email Generation + Send ───────────────────────
    print_step(6, f"GENERATE EMAILS WITH OLLAMA ({Config.OLLAMA_MODEL.upper()})")
    to_send    = verified[:Config.MAX_EMAILS_PER_DAY]
    sent_count = 0
    mailer     = SMTPHandler()

    for i, rec in enumerate(to_send, 1):
        email     = rec["email"]
        company   = rec.get("company", "")
        job_title = rec.get("job_title", "")
        post      = rec.get("post_text", "")
        post_ctx  = f"Role: {job_title}\n{post}" if job_title else post

        print(f"\n[Ollama] [{i}/{len(to_send)}] Generating email for: {email}")
        body    = generate_email_body(post_ctx, company, source="Wellfound")
        subject = generate_subject_line(post_ctx, company)

        # ── STEP 7: Send ─────────────────────────────────────────
        resume_file = str(ROOT / Config.RESUME_PATH) if Config.RESUME_PATH else None
        result = mailer.send_email(
            to_email=email,
            subject=subject,
            body=body,
            attachment_path=resume_file,
        )

        if result.get("status") == "sent":
            db.log_sent_email(email, subject, company)
            sent_count += 1
            print(f"[Mailer] ✅ Sent → {email}")
        else:
            err = result.get("error", "")
            if err and any(k in err.lower() for k in ("refused", "invalid", "550", "not exist")):
                db.mark_email_invalid(email, err[:100])
            print(f"[Mailer] ❌ Failed → {email} | {err}")

        if i < len(to_send):
            mailer._human_send_delay()

    _print_summary(start_time, all_jobs, apply_results, to_send, sent_count, db)
    db.close()

    # Auto-send Day-4..14 follow-ups for Wellfound contacts
    try:
        import importlib.util
        _fu_path = Path(__file__).resolve().parent.parent / "tools" / "follow_up.py"
        _spec = importlib.util.spec_from_file_location("root_follow_up", _fu_path)
        _fu_mod = importlib.util.module_from_spec(_spec)
        _spec.loader.exec_module(_fu_mod)
        _fu_mod.run_followups(dry_run=False, limit=10, sent_collections=["wf_sent_emails"])
    except Exception as fu_err:
        print(f"[Follow-Up] ⚠️ Skipped: {fu_err}")


def _print_summary(start_time, all_jobs, apply_results, emails_sent_list,
                   sent_count, db):
    elapsed = datetime.now() - start_time
    stats   = db.stats()
    applied_ok  = sum(1 for r in apply_results if r.get("status") == "applied")
    external    = sum(1 for r in apply_results if r.get("status") == "external_ats")

    print(f"""
{'=' * 55}
  ✅ WELLFOUND PIPELINE COMPLETE
{'=' * 55}
  Jobs Scraped     : {len(all_jobs)}
  Native Applied   : {applied_ok}
  External ATS     : {external}
  Emails Sent      : {sent_count}
  Time Elapsed     : {str(elapsed).split('.')[0]}
─────────────────────────────────────
  DB: Total Jobs   : {stats['total_jobs_scraped']}
  DB: Total Applied: {stats['total_applied']}
  DB: Emails Found : {stats['total_emails_found']}
  DB: Emails Sent  : {stats['total_emails_sent']}
{'=' * 55}
""")

    ext_jobs = [r for r in apply_results if r.get("status") == "external_ats"]
    if ext_jobs:
        print(f"🔗 EXTERNAL ATS LINKS TO APPLY MANUALLY ({len(ext_jobs)}):")
        for r in ext_jobs[:25]:
            msg_url = (r.get("message") or "").replace("External ATS:", "").strip()
            target_url = msg_url if msg_url.startswith("http") else r.get("apply_url", "")
            print(f"  • {r.get('company', '')} — {r.get('title', '')}: {target_url}")
        print()


if __name__ == "__main__":
    run_pipeline()
