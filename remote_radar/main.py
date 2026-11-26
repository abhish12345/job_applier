"""
remote_radar/main.py
─────────────────────────────────────────────────────────────────
Global Remote, Contract & Freelance Radar
Fetch Public APIs → Filter (AI/ML + Exp + Worldwide/India) →
  1) AI Cold Email Founders/Recruiters (MX verified + Resume PDF)
  2) Export Contract/Freelance Apply Links → exports/remote_contract_jobs.csv

Usage:
    python remote_radar/main.py
    python remote_radar/main.py --dry-run
"""

import argparse
import csv
import re
import sys
from datetime import datetime
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from remote_radar.config import RemoteRadarConfig as Config
from remote_radar.database.mongo_handler import RemoteRadarMongoHandler
from remote_radar.scraper.feed_fetcher import fetch_all_remote_feeds
from ai.ollama_handler import generate_email_body, generate_subject_line, check_ollama_status
from mailer.email_verifier import verify_email
from mailer.smtp_handler import SMTPHandler

EXPORT_CSV = ROOT / "exports" / "remote_contract_jobs.csv"


def is_remote_job_relevant(job: dict) -> tuple[bool, str]:
    loc_low = (job.get("location") or "").strip().lower()
    if not job.get("eligible", True) or re.search(r"\b(?:eea|eu only|emea)\b", loc_low):
        return False, f"Geo restricted ({job.get('location', '')})"

    title = (job.get("title") or "").strip()
    desc = (job.get("description") or "").strip()
    title_low = title.lower()
    full_text = f"{title} {desc}".lower()

    # Skip candidate self-promo / "Who wants to be hired?" posts (e.g. "I'm a software engineer...")
    if re.search(
        r"\b(?:i['’]?m|i am)\s+(?:a|an)\s+(?:software|backend|frontend|full[- ]?stack|ai|ml|machine learning|data)\s+(?:engineer|developer|scientist)\b",
        full_text,
    ) and not re.search(r"\b(?:we['’]?re|we are|is)\s+hiring\b|\bjoin\s+(?:our|us)\b", full_text):
        return False, f"Candidate self-promo post excluded: {title}"

    # Title guard: require engineering/AI/data role and skip sales/legal/support/raters
    non_target_titles = [
        "account executive", "corporate counsel", "counsel", "executive assistant",
        "renewals manager", "revenue operations", "region head", "audio transcription",
        "sales", "recruiter", "talent acquisition", "marketing", "customer support",
        "technical support", "product support", "campus ambassador", "legal",
    ]
    core_eng_terms = [
        "engineer", "developer", "scientist", "analyst", "researcher",
        "ml", "ai", "python", "data", "deep learning", "nlp", "llm",
        "computer vision", "intern", "architect", "devops", "mlops", "software",
    ]
    has_core = any(
        (re.search(r"\b" + re.escape(t) + r"\b", title_low) if len(t) <= 4 else t in title_low)
        for t in core_eng_terms
    )
    if any(nt in title_low for nt in non_target_titles) or not has_core:
        return False, f"Non-engineering title excluded: {title}"

    matched = [
        kw for kw in Config.TARGET_ROLE_KEYWORDS
        if (
            re.search(r"\b" + re.escape(kw.lower()) + r"\b", full_text)
            if len(kw.strip()) <= 4
            else kw.lower() in full_text
        )
    ]
    if not matched:
        return False, "No target keywords"

    if Config.MAX_TARGET_EXPERIENCE <= 3.0:
        senior_terms = [
            "senior", "sr.", "sr ", "lead", "principal", "staff",
            "director", "vp", "head of", "architect", "founding",
        ]
        junior_terms = ["junior", "jr", "intern", "associate", "entry", "fresher", "new grad"]
        title_and_loc = f"{title_low} {loc_low}"
        has_jun = any(re.search(r"\b" + re.escape(t) + r"\b", title_low) for t in junior_terms)
        has_sen = any(re.search(r"\b" + re.escape(t) + r"\b", title_and_loc) for t in senior_terms)
        if has_sen and not has_jun:
            return False, f"Senior title excluded: {title}"

    min_exp = float(job.get("min_exp") or 0.0)
    if min_exp > Config.MAX_TARGET_EXPERIENCE:
        return False, f"Min exp {min_exp:.0f}y > {Config.MAX_TARGET_EXPERIENCE:.0f}y"

    return True, f"Matched: {matched[:3]}"


def _export_csv(jobs: list[dict]):
    EXPORT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with open(EXPORT_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["source", "job_type", "company", "title", "location", "salary", "apply_url", "emails", "posted_at"],
        )
        writer.writeheader()
        for j in jobs:
            writer.writerow({
                "source":    j.get("source", ""),
                "job_type":  j.get("job_type", ""),
                "company":   j.get("company", ""),
                "title":     j.get("title", ""),
                "location":  j.get("location", ""),
                "salary":    j.get("salary", ""),
                "apply_url": j.get("apply_url", ""),
                "emails":    ", ".join(j.get("emails", [])),
                "posted_at": j.get("posted_at", ""),
            })


def run_pipeline(dry_run: bool = False):
    start_time = datetime.now()
    Config.display()

    db = RemoteRadarMongoHandler(
        Config.MONGO_URI, Config.MONGO_DB,
        Config.RR_JOBS_COLLECTION, Config.RR_EMAILS_COLLECTION, Config.RR_SENT_COLLECTION,
    )

    # ── STEP 1: Fetch Global APIs / Load Backlog ─────────────────
    if Config.SCRAPE_MODE:
        print("\n[Step 1] Fetching Worldwide Remote, Contract & Freelance APIs...")
        all_jobs = fetch_all_remote_feeds(Config.SOURCES)
        eligible_fetched = [j for j in all_jobs if is_remote_job_relevant(j)[0]]
        new_saved = sum(1 for j in eligible_fetched if db.save_job(j))
        filtered_out = len(all_jobs) - len(eligible_fetched)
        print(
            f"[Step 1] 💾 {new_saved} new relevant jobs saved "
            f"({len(eligible_fetched) - new_saved} refreshed/duplicate, {filtered_out} filtered out)"
        )
    else:
        print("\n[Step 1] Loading saved jobs from MongoDB...")
        all_jobs = list(db.jobs.find({}))
        print(f"[Step 1] 📂 Loaded {len(all_jobs)} jobs")

    # ── STEP 2: Filter & Prioritize Contract / Freelance + Cleanup ─
    relevant = []
    rejected_ids: list[str] = []
    for j in all_jobs:
        if is_remote_job_relevant(j)[0]:
            relevant.append(j)
        elif j.get("job_id"):
            rejected_ids.append(j["job_id"])

    if Config.SCRAPE_MODE:
        rejected_ids.extend(
            doc["job_id"]
            for doc in db.jobs.find({})
            if doc.get("job_id") and not is_remote_job_relevant(doc)[0]
        )
    cleaned_count = db.clean_irrelevant_jobs(rejected_ids)
    if cleaned_count:
        print(f"[Step 2] 🧹 Cleaned {cleaned_count} irrelevant/ineligible jobs from rr_scraped_jobs")
    if Config.CONTRACT_FIRST:
        contracts = sorted([j for j in relevant if j.get("job_type") in ("contract", "freelance")],
                           key=lambda x: str(x.get("posted_at", "")), reverse=True)
        others = sorted([j for j in relevant if j.get("job_type") not in ("contract", "freelance")],
                        key=lambda x: str(x.get("posted_at", "")), reverse=True)
        relevant = contracts + others

    contract_count = sum(1 for j in relevant if j.get("job_type") in ("contract", "freelance"))
    print(f"\n[Step 2] 🎯 {len(relevant)} eligible global matches ({contract_count} Contract/Freelance | {len(all_jobs) - len(relevant)} skipped)")

    _export_csv(relevant)
    print(f"[Step 2] 📄 Exported {len(relevant)} worldwide links → {EXPORT_CSV}")

    # ── STEP 3: Save & MX-Verify Direct Recruiter Emails ─────────
    new_emails = 0
    for j in relevant:
        for em in j.get("emails", []):
            rec = {
                "email":     em,
                "company":   j.get("company", ""),
                "job_title": j.get("title", ""),
                "job_type":  j.get("job_type", ""),
                "source":    j.get("source", "Remote Job Board"),
                "post_text": j.get("description", "")[:1500],
                "apply_url": j.get("apply_url", ""),
            }
            if db.save_email(rec):
                new_emails += 1
    print(f"\n[Step 3] 📧 {new_emails} new direct founder/recruiter emails saved")

    pending = db.get_pending_emails(Config.EMAIL_COOLDOWN_DAYS)
    verified = []
    for rec in pending[:Config.MAX_EMAILS_PER_DAY]:
        em = rec.get("email", "")
        ok, reason = verify_email(em)
        if ok:
            verified.append(rec)
        else:
            if em:
                db.mark_email_invalid(em, reason or "invalid_mx")
    print(f"[Step 3] ✅ {len(verified)} MX-verified emails ready (dry_run={dry_run})")

    # ── STEP 4: Cold Email Dispatch ──────────────────────────────
    sent_count = 0
    if verified and not dry_run:
        ollama = check_ollama_status()
        if not ollama["running"]:
            print("[Step 4] ⚠️  Ollama not reachable — using fallback templates")
        mailer = SMTPHandler()
        resume_file = str(ROOT / Config.RESUME_PATH) if Config.RESUME_PATH else None

        for i, rec in enumerate(verified, 1):
            em = rec["email"]
            comp = rec.get("company", "")
            jtitle = rec.get("job_title", "")
            jtype = rec.get("job_type", "")
            src = rec.get("source", "Remote Job Board")
            ctx = f"Role ({jtype}): {jtitle}\n{rec.get('post_text', '')}" if jtitle else rec.get("post_text", "")

            print(f"[Mailer] [{i}/{len(verified)}] Generating {src} pitch for {em}...")
            body = generate_email_body(ctx, comp, source=src)
            subject = generate_subject_line(ctx, comp)
            res = mailer.send_email(to_email=em, subject=subject, body=body, attachment_path=resume_file)
            if res.get("status") == "sent":
                db.log_sent_email(em, subject, comp, source=src)
                sent_count += 1
            else:
                err = res.get("error", "")
                if err and any(k in err.lower() for k in ("refused", "invalid", "550", "not exist")):
                    db.mark_email_invalid(em, err[:100])
            if i < len(verified):
                mailer._human_send_delay()
    elif dry_run and verified:
        for i, rec in enumerate(verified[:10], 1):
            print(f"  [Dry-Run Email {i}] {rec['email']} | {rec.get('source')} | {rec.get('company')} — {rec.get('job_title')}")

    # Preview top 15 matches
    print("\n🔗 TOP WORLDWIDE REMOTE / CONTRACT / FREELANCE MATCHES:")
    for i, j in enumerate(relevant[:15], 1):
        print(f"  {i:2d}. [{j['source']} | {j['job_type'].upper()}] {j['company']} — {j['title']} ({j['location']})")
        print(f"      {j['apply_url']}")

    elapsed = str(datetime.now() - start_time).split(".")[0]
    print(f"\n[Remote Radar] 🏁 Done in {elapsed} | Total matched: {len(relevant)} | Emails sent: {sent_count}")
    db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Global Remote, Contract & Freelance Job Radar")
    parser.add_argument("--dry-run", action="store_true", help="Fetch, filter, and export CSV without sending emails")
    args = parser.parse_args()
    run_pipeline(dry_run=args.dry_run)
