"""
tools/follow_up.py
─────────────────────────────────────────────────────────────────
Polite Day-4 to Day-14 Follow-Up Outreach Automator
Finds non-replied, non-bounced contacts across LinkedIn, Wellfound,
and Naukri sent collections and sends one brief, polite follow-up.

Usage:
    python tools/follow_up.py --dry-run   # Preview eligible contacts without sending
    python tools/follow_up.py             # Send up to 20 follow-ups safely
"""

import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from pymongo import MongoClient

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import Config
from mailer.smtp_handler import SMTPHandler
from ai.ollama_handler import _call_ollama, clean_email_body

DEFAULT_MAX_FOLLOWUPS = 20
MIN_AGE_DAYS = 4
MAX_AGE_DAYS = 14


def _build_followup_body(company: str, orig_subject: str) -> str:
    prompt = (
        f"You are {Config.YOUR_NAME}, an {Config.YOUR_ROLE} with {Config.YOUR_EXPERIENCE} of experience "
        f"in {Config.YOUR_SKILLS}.\n"
        f"Write a very brief (40-55 words), polite Day-4 follow-up email to a recruiter/founder at "
        f"'{company or 'your team'}' regarding your earlier application ('{orig_subject}').\n"
        "Mention you're serving notice / available within 30 days, re-attach your resume, "
        "and ask if they're open to a quick 15-minute intro call.\n"
        "No greetings like 'Greetings', no sign-off (signature is appended automatically). Output body only."
    )
    ai_body = _call_ollama(prompt, max_tokens=150, temperature=0.5, retries=1)
    if ai_body:
        return clean_email_body(ai_body)

    comp_phrase = f" at {company}" if company and company.lower() != "your team" else ""
    notice = getattr(Config, "NOTICE_PERIOD", "30 days")
    return (
        f"Hi there,\n\n"
        f"I wanted to briefly follow up on my earlier note regarding the {Config.YOUR_ROLE} opportunity{comp_phrase}. "
        f"I bring {Config.YOUR_EXPERIENCE} of hands-on experience building production LLM/RAG pipelines, PyTorch models, and FastAPI services, and can join within {notice}.\n\n"
        f"I've re-attached my resume — would you be open to a quick 15-minute call this week?"
    )


def run_followups(dry_run: bool = False, limit: int = DEFAULT_MAX_FOLLOWUPS, sent_collections: list[str] | None = None):
    client = MongoClient(Config.MONGO_URI, serverSelectionTimeoutMS=5000)
    db = client[Config.MONGO_DB]

    now_utc = datetime.now(timezone.utc)
    min_cutoff = now_utc - timedelta(days=MIN_AGE_DAYS)
    max_cutoff = now_utc - timedelta(days=MAX_AGE_DAYS)
    min_naive = min_cutoff.replace(tzinfo=None)
    max_naive = max_cutoff.replace(tzinfo=None)

    # Collect all permanently invalid / bounced / replied emails across platforms
    blocked_emails: set[str] = set()
    for em_col in ["extracted_emails", "wf_extracted_emails", "naukri_extracted_emails", "rr_extracted_emails", "ng_extracted_emails"]:
        for d in db[em_col].find({"status": {"$in": ["invalid", "invalid_mx", "bounced"]}}, {"email": 1}):
            if d.get("email"):
                blocked_emails.add(d["email"].lower().strip())
    for d in db[Config.MONGO_RESPONSES_COLLECTION].find({}, {"email": 1}):
        if d.get("email"):
            blocked_emails.add(d["email"].lower().strip())

    # Gather eligible non-replied, non-followed-up contacts from 4-14 days ago
    candidates: list[tuple[str, dict]] = []
    seen_emails: set[str] = set()
    if sent_collections is None:
        sent_collections = [Config.MONGO_SENT_COLLECTION, "wf_sent_emails", "naukri_sent_emails", "rr_sent_emails", "ng_sent_emails"]

    for col_name in sent_collections:
        query = {
            "follow_up_sent": {"$ne": True},
            "status": {"$nin": ["replied", "bounced", "invalid"]},
            "$or": [
                {"sent_at": {"$lte": min_cutoff, "$gte": max_cutoff}},
                {"sent_at": {"$lte": min_naive, "$gte": max_naive}},
            ],
        }
        for doc in db[col_name].find(query).sort("sent_at", -1):
            em = (doc.get("email") or "").lower().strip()
            if not em or em in seen_emails or em in blocked_emails:
                continue
            seen_emails.add(em)
            candidates.append((col_name, doc))

    to_process = candidates[:limit]
    print("=" * 64)
    print(f"  📬 FOLLOW-UP OUTREACH ({'DRY RUN' if dry_run else 'LIVE'})")
    print(f"  Window: {MIN_AGE_DAYS}-{MAX_AGE_DAYS} days ago | Eligible: {len(candidates)} | Batch: {len(to_process)}")
    print("=" * 64)

    if dry_run:
        for idx, (col_name, doc) in enumerate(to_process, 1):
            print(f"  {idx:2d}. [{col_name}] {doc.get('email')} | {doc.get('company', '')} | {doc.get('subject', '')}")
        client.close()
        return

    if not to_process:
        print("  ✅ No pending follow-ups in window.")
        client.close()
        return

    mailer = SMTPHandler()
    resume_file = str(ROOT / Config.RESUME_PATH) if Config.RESUME_PATH else None
    sent_count = 0

    for idx, (col_name, doc) in enumerate(to_process, 1):
        em = doc["email"].strip()
        company = (doc.get("company") or "").strip()
        orig_subj = (doc.get("subject") or f"Application: {Config.YOUR_ROLE}").strip()
        subject = orig_subj if orig_subj.lower().startswith("re:") else f"Re: {orig_subj}"
        body = _build_followup_body(company, orig_subj)

        res = mailer.send_email(
            to_email=em,
            subject=subject,
            body=body,
            attachment_path=resume_file,
        )
        if res.get("status") == "sent":
            db[col_name].update_one(
                {"_id": doc["_id"]},
                {"$set": {"follow_up_sent": True, "follow_up_at": datetime.now(timezone.utc)}},
            )
            sent_count += 1
            print(f"  [{idx}/{len(to_process)}] ✅ Followed up → {em}")
        else:
            err = res.get("error", "")
            print(f"  [{idx}/{len(to_process)}] ❌ Failed → {em} | {err}")

        if idx < len(to_process):
            mailer._human_send_delay()

    print(f"\n  🏁 Follow-ups sent: {sent_count}/{len(to_process)}")
    client.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Send polite Day-4 follow-ups to non-replied contacts.")
    parser.add_argument("--dry-run", action="store_true", help="Preview eligible follow-ups without sending")
    parser.add_argument("--limit", type=int, default=DEFAULT_MAX_FOLLOWUPS, help="Max follow-ups to send")
    args = parser.parse_args()
    run_followups(dry_run=args.dry_run, limit=args.limit)
