"""
remote_radar/main.py
─────────────────────────────────────────────────────────────────
Global Startup ATS Radar & Auto-Applier
Fetch Ashby / Greenhouse / Lever / HN Hiring → Filter (Worldwide Remote,
All India Relocation, or Visa Sponsored + <= 3 yrs + Fresh <= 30d) →
  1) Auto-Apply directly to Ashby / Greenhouse / Lever forms (Playwright + Resume PDF)
  2) Cold Email Founder/Recruiter Emails (MX verified + Ollama AI + Resume PDF)
  3) Export clean matches → exports/remote_contract_jobs.csv
"""

import argparse
import csv
import re
import sys
from datetime import datetime, timezone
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
from remote_radar.scraper.feed_fetcher import fetch_all_ats_feeds
from remote_radar.scraper.ats_auto_apply import auto_apply_ats_jobs
from ai.ollama_handler import generate_email_body, generate_subject_line, check_ollama_status
from mailer.email_verifier import verify_email
from mailer.smtp_handler import SMTPHandler

EXPORT_CSV = ROOT / "exports" / "remote_contract_jobs.csv"


def _is_fresh(posted_at: str, max_days: int) -> bool:
    if max_days <= 0 or not posted_at:
        return True
    s = str(posted_at).strip()
    try:
        if s.isdigit():
            ts = float(s) / 1000.0 if len(s) >= 13 else float(s)
            dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        else:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - dt).total_seconds() / 86400.0 <= max_days
    except Exception:
        return True


def is_remote_job_relevant(job: dict) -> tuple[bool, str]:
    if not job.get("eligible", True):
        return False, job.get("eligibility_reason") or f"Ineligible ({job.get('location', '')})"

    if not _is_fresh(job.get("posted_at", ""), Config.FRESHNESS_DAYS):
        return False, f"Older than {Config.FRESHNESS_DAYS} days"

    title = (job.get("title") or "").strip()
    desc = (job.get("description") or "").strip()
    title_low = title.lower()
    loc_low = (job.get("location") or "").lower()
    full_text = f"{title} {desc}".lower()

    # Skip HN candidate self-promo posts
    if re.search(
        r"\b(?:i['’]?m|i am)\s+(?:a|an)\s+(?:software|backend|frontend|full[- ]?stack|ai|ml|machine learning|data)\s+(?:engineer|developer|scientist)\b",
        full_text,
    ) and not re.search(r"\b(?:we['’]?re|we are|is)\s+hiring\b|\bjoin\s+(?:our|us)\b", full_text):
        return False, f"Candidate self-promo post excluded: {title}"

    non_target_titles = [
        "account executive", "corporate counsel", "counsel", "executive assistant",
        "renewals manager", "revenue operations", "business operations", "region head",
        "audio transcription", "product designer", "coordinator", "sales", "recruiter",
        "talent acquisition", "marketing", "customer support", "technical support",
        "product support", "campus ambassador", "legal", "hr ",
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
            "director", "vp", "head of", "architect", "founding", "manager",
        ]
        junior_terms = ["junior", "jr", "intern", "associate", "entry", "fresher", "new grad"]
        has_jun = any(re.search(r"\b" + re.escape(t) + r"\b", title_low) for t in junior_terms)
        has_sen = any(re.search(r"\b" + re.escape(t) + r"\b", f"{title_low} {loc_low}") for t in senior_terms)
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
            fieldnames=["source", "ats_type", "eligibility_reason", "company", "title", "location", "apply_url", "emails", "posted_at"],
        )
        writer.writeheader()
        for j in jobs:
            writer.writerow({
                "source":             j.get("source", ""),
                "ats_type":           j.get("ats_type", ""),
                "eligibility_reason": j.get("eligibility_reason", ""),
                "company":            j.get("company", ""),
                "title":              j.get("title", ""),
                "location":           j.get("location", ""),
                "apply_url":          j.get("apply_url", ""),
                "emails":             ", ".join(j.get("emails", [])),
                "posted_at":          j.get("posted_at", ""),
            })


def run_pipeline(dry_run: bool = False):
    start_time = datetime.now()
    Config.display()

    db = RemoteRadarMongoHandler(
        Config.MONGO_URI, Config.MONGO_DB,
        Config.RR_JOBS_COLLECTION, Config.RR_EMAILS_COLLECTION,
        Config.RR_SENT_COLLECTION, Config.RR_APPLIED_COLLECTION,
    )

    # ── STEP 1: Fetch Direct Startup ATS APIs + HN Hiring ────────
    if Config.SCRAPE_MODE:
        print("\n[Step 1] Fetching Direct Startup ATS Boards + HN Hiring...")
        all_jobs = fetch_all_ats_feeds(Config)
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

    # ── STEP 2: Filter, Clean DB & Export CSV ────────────────────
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

    relevant.sort(key=lambda x: str(x.get("posted_at", "")), reverse=True)
    print(f"\n[Step 2] 🎯 {len(relevant)} eligible startup matches ({len(all_jobs) - len(relevant)} skipped)")
    _export_csv(relevant)
    print(f"[Step 2] 📄 Exported {len(relevant)} matches → {EXPORT_CSV}")

    # ── STEP 3: Auto-Apply on Ashby / Greenhouse / Lever ─────────
    apply_summary = {"applied": 0, "failed": 0, "skipped": 0}
    if Config.AUTO_APPLY and not dry_run:
        used_24h = db.get_applies_last_24h()
        rem_quota = max(0, Config.MAX_APPLIES_PER_DAY - used_24h)
        relevant_ids = {j.get("job_id") for j in relevant}
        pending_apply = [j for j in db.get_jobs_not_applied(Config.APPLY_COOLDOWN_DAYS) if j.get("job_id") in relevant_ids]
        ats_pending = [j for j in pending_apply if j.get("ats_type") in ("ashby", "greenhouse", "lever")][:rem_quota]
        print(f"\n[Step 3] 🤖 Auto-Apply: {len(ats_pending)} ATS forms queued (24h quota {used_24h}/{Config.MAX_APPLIES_PER_DAY})")
        if ats_pending:
            apply_summary = auto_apply_ats_jobs(ats_pending, Config, db, rem_quota)

    # ── STEP 4: Save, MX-Verify & Cold Email Founder/Recruiters ──
    new_emails = 0
    for j in relevant:
        for em in j.get("emails", []):
            rec = {
                "email":     em,
                "company":   j.get("company", ""),
                "job_title": j.get("title", ""),
                "job_type":  j.get("job_type", ""),
                "source":    j.get("source", "Startup ATS Radar"),
                "post_text": j.get("description", "")[:1500],
                "apply_url": j.get("apply_url", ""),
            }
            if db.save_email(rec):
                new_emails += 1
    print(f"\n[Step 4] 📧 {new_emails} new direct founder/recruiter emails saved")

    pending = db.get_pending_emails(Config.EMAIL_COOLDOWN_DAYS)
    verified = []
    for rec in pending[:Config.MAX_EMAILS_PER_DAY]:
        em = rec.get("email", "")
        ok, reason = verify_email(em)
        if ok:
            verified.append(rec)
        elif em:
            db.mark_email_invalid(em, reason or "invalid_mx")
    print(f"[Step 4] ✅ {len(verified)} MX-verified emails ready (dry_run={dry_run})")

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
            src = rec.get("source", "Startup ATS Radar")
            ctx = f"Role: {jtitle}\n{rec.get('post_text', '')}" if jtitle else rec.get("post_text", "")
            body = generate_email_body(ctx, comp, source=src)
            subject = generate_subject_line(ctx, comp)
            res = mailer.send_email(to_email=em, subject=subject, body=body, attachment_path=resume_file)
            if res.get("status") == "sent":
                db.log_sent_email(em, subject, comp, source=src)
                sent_count += 1
            if i < len(verified):
                mailer._human_send_delay()

    print("\n🔗 TOP ELIGIBLE STARTUP MATCHES:")
    for i, j in enumerate(relevant[:15], 1):
        print(f"  {i:2d}. [{j['source']} | {j.get('eligibility_reason', '')}] {j['title']} ({j['location']})")
        print(f"      {j['apply_url']}")

    elapsed = str(datetime.now() - start_time).split(".")[0]
    print(f"\n[Startup Radar] 🏁 Done in {elapsed} | Matched: {len(relevant)} | Applied: {apply_summary['applied']} | Failed: {apply_summary['failed']} | Emails sent: {sent_count}")
    db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Direct Startup ATS Radar & Auto-Applier")
    parser.add_argument("--dry-run", action="store_true", help="Fetch, filter, and export CSV without applying or sending emails")
    args = parser.parse_args()
    run_pipeline(dry_run=args.dry_run)
