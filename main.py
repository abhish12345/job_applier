"""
main.py - Master Pipeline Orchestrator
LinkedIn Post Scraper → Email Extractor → MongoDB Dedup → Ollama AI → SMTP Sender

Run: python main.py
"""

import sys
import os
import time
import random
from datetime import datetime

# ── Setup path ─────────────────────────────────────────────
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import Config
from database.mongo_handler import MongoHandler
from scraper.session_manager import get_authenticated_browser
from scraper.linkedin_scraper import run_scraper
from scraper.email_extractor import extract_emails_from_posts
from ai.ollama_handler import generate_email_body, generate_subject_line, check_ollama_status
from ai.relevance_filter import is_job_relevant
from mailer.email_verifier import verify_email
from mailer.smtp_handler import SMTPHandler


def print_banner():
    print("""
╔══════════════════════════════════════════════════════════╗
║        LinkedIn AI Job Application Automator             ║
║        Scrape → Extract → Deduplicate → AI Email → Send  ║
╚══════════════════════════════════════════════════════════╝
    """)


def print_mode_banner(scrape_mode: bool):
    if scrape_mode:
        print("""
┌──────────────────────────────────────────────────────────┐
│  🟢 MODE: FULL PIPELINE                                  │
│     LinkedIn Scrape ➜ Extract ➜ AI Email ➜ Send        │
└──────────────────────────────────────────────────────────┘""")
    else:
        print("""
┌──────────────────────────────────────────────────────────┐
│  🟡 MODE: EMAIL-ONLY (MongoDB Backlog)                   │
│     Skipping scrape ➜ Using saved emails ➜ AI Email ➜ Send│
└──────────────────────────────────────────────────────────┘""")


def print_step(step: int, title: str):
    print(f"\n{'='*55}")
    print(f"  STEP {step}: {title}")
    print(f"{'='*55}")


def run_pipeline():
    """Main pipeline execution"""
    print_banner()
    print_mode_banner(Config.SCRAPE_MODE)
    start_time = datetime.now()

    # ── Validate Config ────────────────────────────────────
    print("[Init] Validating configuration...")
    try:
        Config.validate()
        Config.display()
    except ValueError as e:
        print(f"\n{e}")
        sys.exit(1)

    # ── Check Ollama Status ────────────────────────────────
    print("\n[Init] Checking Ollama status...")
    ollama_status = check_ollama_status()
    if ollama_status["running"]:
        print(f"[Init] ✅ Ollama running | Model '{Config.OLLAMA_MODEL}' available: {ollama_status['model_available']}")
        if not ollama_status["model_available"]:
            print(f"[Init] ⚠️  Available models: {ollama_status['available_models']}")
            print(f"[Init] ⚠️  Run: ollama pull {Config.OLLAMA_MODEL}")
    else:
        print("[Init] ⚠️  Ollama not running. Will use fallback email template.")

    # ── Connect to MongoDB ─────────────────────────────────
    print("\n[Init] Connecting to MongoDB...")
    db = MongoHandler()

    # ── Track totals for summary (initialized here so always defined) ──────
    all_posts = []
    email_records = []

    if Config.SCRAPE_MODE:
        # ─────────────────────────────────────────────────────────
        # STEP 1: Scrape LinkedIn Posts
        # ─────────────────────────────────────────────────────────
        print_step(1, "SCRAPE LINKEDIN POSTS")

        playwright, browser, context, page = get_authenticated_browser()
        try:
            all_posts = run_scraper(page)
        finally:
            browser.close()
            playwright.stop()

        if not all_posts:
            print("\n[Pipeline] ⚠️  No posts scraped — falling through to MongoDB backlog...")

        # Save posts to MongoDB
        new_posts = 0
        for post in all_posts:
            if db.save_post(post):
                new_posts += 1
        if all_posts:
            print(f"[Pipeline] 💾 Saved {new_posts} new posts to MongoDB ({len(all_posts) - new_posts} duplicates skipped)")

        # ─────────────────────────────────────────────────────────
        # STEP 2: Filter by Relevancy & Experience Level
        # ─────────────────────────────────────────────────────────
        print_step(2, "FILTER BY RELEVANCY & EXPERIENCE")
        print(f"[Filter] Target Keywords: {', '.join(Config.TARGET_ROLE_KEYWORDS[:5])}...")
        print(f"[Filter] Maximum Target Exp: <= {Config.MAX_TARGET_EXPERIENCE} years")

        relevant_posts = []
        skipped_count = 0
        for post in all_posts:
            text = post.get("post_text", "")
            is_rel, reason = is_job_relevant(text)
            if is_rel:
                relevant_posts.append(post)
            else:
                skipped_count += 1

        print(f"[Filter] 🎯 {len(relevant_posts)} relevant posts kept | {skipped_count} skipped")

        # ─────────────────────────────────────────────────────────
        # STEP 3: Extract Email Addresses
        # ─────────────────────────────────────────────────────────
        print_step(3, "EXTRACT EMAIL ADDRESSES")

        if relevant_posts:
            email_records = extract_emails_from_posts(relevant_posts)
            new_emails = 0
            for record in email_records:
                if db.save_email(record):
                    new_emails += 1
            print(f"[Pipeline] 💾 {new_emails} new emails saved | {len(email_records) - new_emails} already in DB")
        else:
            print("[Pipeline] ℹ️  No relevant posts — will still check MongoDB backlog below.")

    else:
        # ─────────────────────────────────────────────────────────
        # SCRAPE_MODE = false → skip Steps 1-3 entirely
        # ─────────────────────────────────────────────────────────
        print("\n[Pipeline] ⏭️  SCRAPE_MODE=false — Skipping Steps 1-3 (no browser launched)")
        print("[Pipeline] 📂 Loading emails directly from MongoDB backlog...")

    # ─────────────────────────────────────────────────────────
    # STEP 4: Filter via MongoDB (Cooldown Check)
    # ─────────────────────────────────────────────────────────
    print_step(4, f"COOLDOWN FILTER ({Config.EMAIL_COOLDOWN_DAYS} DAYS)")

    pending_emails = db.get_pending_emails()

    if not pending_emails:
        print(f"[Pipeline] ✅ All emails are on cooldown (mailed within last {Config.EMAIL_COOLDOWN_DAYS} days)")
        print("[Pipeline] Nothing to send today.")
        db.close()
        return

    # ─────────────────────────────────────────────────────────
    # STEP 5: Validate Email Addresses (DNS MX & Anti-Bounce Check)
    # ─────────────────────────────────────────────────────────
    print_step(5, "VERIFY RECIPIENT EMAILS (DNS & MX RECORDS)")

    verified_emails = []
    for record in pending_emails:
        target_email = record.get("email", "")
        is_valid, reason = verify_email(target_email)
        if is_valid:
            verified_emails.append(record)
            print(f"[Verifier] ✅ {target_email} -> Active Mail Server confirmed")
        else:
            print(f"[Verifier] ⚠️  Skipping {target_email}: {reason}")
            db.mark_email_invalid(target_email, reason)

    if not verified_emails:
        print("[Pipeline] ⚠️  No valid emails with active mail servers found. Stopping.")
        db.close()
        return

    # Respect daily max limit
    if len(verified_emails) > Config.MAX_EMAILS_PER_DAY:
        print(f"[Pipeline] ⚠️  {len(verified_emails)} emails verified, limiting to {Config.MAX_EMAILS_PER_DAY}/day")
        verified_emails = verified_emails[:Config.MAX_EMAILS_PER_DAY]

    print(f"[Pipeline] 🎯 {len(verified_emails)} verified emails ready to send")

    # ─────────────────────────────────────────────────────────
    # STEP 6: Interleaved AI Email Generation & SMTP Dispatch
    # ─────────────────────────────────────────────────────────
    print_step(6, f"AI EMAIL GENERATION & DISPATCH ({Config.OLLAMA_MODEL.upper()})")

    mailer = SMTPHandler()
    if not mailer.test_connection():
        print("[Pipeline] ❌ SMTP connection failed. Check your .env SMTP settings.")
        db.close()
        return

    results = []
    total_verified = len(verified_emails)

    for i, record in enumerate(verified_emails, 1):
        target_email = record["email"]
        company = record.get("company", "")
        post_text = record.get("post_text", "AI/ML job opportunity")
        post_url = record.get("post_url", "")

        print(f"\n[Pipeline] [{i}/{total_verified}] Composing email for: {target_email} ({company or 'Direct Recruiter'})...")

        gen_start = time.time()
        body = generate_email_body(post_text, company)
        subject = generate_subject_line(post_text, company)
        gen_duration = time.time() - gen_start

        # Dispatch immediately
        result = mailer.send_email(
            to_email=target_email,
            subject=subject,
            body=body,
            attachment_path=Config.RESUME_PATH,
            company_name=company,
        )
        results.append(result)

        if result.get("status") == "sent":
            db.log_sent_email(
                email=target_email,
                subject=subject,
                body=body,
                post_url=post_url,
                company=company,
            )
            print(f"[Pipeline] ✅ Sent & logged to MongoDB ({sum(1 for r in results if r.get('status') == 'sent')}/{total_verified})")
        else:
            db.update_email_status(target_email, "bounced")
            print(f"[Pipeline] ❌ Send failed: {result.get('error')}")

        # Intelligent Pacing Delay:
        # Subtract generation time from configured delay to maintain smooth human pacing without wasted idle time
        if i < total_verified:
            base_delay = Config.DELAY_BETWEEN_EMAILS
            remaining_delay = max(5.0, base_delay - gen_duration)
            jitter = random.uniform(-2.0, 4.0)
            final_delay = max(5.0, remaining_delay + jitter)
            print(f"[Pipeline] ⏳ Pacing delay: {final_delay:.1f}s before next email...")
            time.sleep(final_delay)

    # ─────────────────────────────────────────────────────────
    # FINAL SUMMARY
    # ─────────────────────────────────────────────────────────
    elapsed = (datetime.now() - start_time).seconds
    stats = db.get_stats()

    mode_str = "🟢 FULL PIPELINE" if Config.SCRAPE_MODE else "🟡 EMAIL-ONLY MODE"
    posts_scraped_display = len(all_posts) if Config.SCRAPE_MODE else "(skipped)"
    emails_extracted_display = len(email_records) if Config.SCRAPE_MODE else "(skipped)"

    print(f"""
╔══════════════════════════════════════════════════════════╗
║                   PIPELINE COMPLETE ✅                   ║
╠══════════════════════════════════════════════════════════╣
║  Run Mode               : {mode_str:<30}║
║  Posts Scraped Today    : {str(posts_scraped_display):<30}║
║  Emails Extracted       : {str(emails_extracted_display):<30}║
║  Emails Sent Today      : {sum(1 for r in results if r['status']=='sent'):<30}║
║  Failed                 : {sum(1 for r in results if r['status']=='failed'):<30}║
╠══════════════════════════════════════════════════════════╣
║  ALL TIME STATS                                          ║
║  Total Posts in DB      : {stats['total_posts_scraped']:<30}║
║  Total Emails in DB     : {stats['total_emails_extracted']:<30}║
║  Total Sent             : {stats['total_sent']:<30}║
║  Replies Received       : {stats['replied']:<30}║
║  Reply Rate             : {stats['reply_rate']:<30}║
╠══════════════════════════════════════════════════════════╣
║  Time Taken             : {f"{elapsed}s":<30}║
╚══════════════════════════════════════════════════════════╝
    """)

    db.close()

    # Auto-send Day-4..14 follow-ups for LinkedIn contacts
    try:
        from tools.follow_up import run_followups
        run_followups(dry_run=False, limit=15, sent_collections=[Config.MONGO_SENT_COLLECTION])
    except Exception as fu_err:
        print(f"[Follow-Up] ⚠️ Skipped: {fu_err}")


if __name__ == "__main__":
    run_pipeline()
