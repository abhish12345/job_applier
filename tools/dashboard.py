"""
tools/dashboard.py
─────────────────────────────────────────────────────────────────
Unified Cross-Platform Funnel Analytics Dashboard
Reports live MongoDB metrics across LinkedIn, Wellfound, and Naukri.

Usage:
    python tools/dashboard.py
"""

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


def _count_window(col, date_field: str, query: dict, hours: int = 0, days: int = 0) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours, days=days)
    # Match both timezone-aware UTC and naive UTC datetimes safely
    naive_cutoff = cutoff.replace(tzinfo=None)
    return col.count_documents({
        **query,
        "$or": [
            {date_field: {"$gte": cutoff}},
            {date_field: {"$gte": naive_cutoff}},
        ],
    })


def print_dashboard():
    """Query MongoDB and print the unified funnel across all three platforms."""
    client = MongoClient(Config.MONGO_URI, serverSelectionTimeoutMS=5000)
    db = client[Config.MONGO_DB]

    print("=" * 64)
    print("  📊 UNIFIED JOB AUTOMATION FUNNEL (LinkedIn + Wellfound + Naukri)")
    print("=" * 64)

    # ── 1. Wellfound ─────────────────────────────────────────────
    wf_jobs = db["wf_scraped_jobs"]
    wf_app = db["wf_applied_jobs"]
    wf_em = db["wf_extracted_emails"]
    wf_sent = db["wf_sent_emails"]

    print("\n[Wellfound]")
    print(f"  Scraped Jobs     : {wf_jobs.count_documents({})}")
    print(f"  Applied (Total)  : {wf_app.count_documents({'status': 'applied'})}"
          f" | 24h: {_count_window(wf_app, 'applied_at', {'status': 'applied'}, hours=24)}"
          f" | 7d: {_count_window(wf_app, 'applied_at', {'status': 'applied'}, days=7)}")
    print(f"  Ineligible / 404 : {wf_app.count_documents({'status': 'ineligible'})} ineligible"
          f" | {wf_app.count_documents({'status': 'closed'})} closed"
          f" | {wf_app.count_documents({'status': 'failed'})} failed")
    print(f"  External ATS     : {wf_app.count_documents({'status': 'external_ats'})}")
    print(f"  Cold Emails      : {wf_em.count_documents({})} found"
          f" | {wf_em.count_documents({'status': 'invalid'})} invalid"
          f" | {wf_sent.count_documents({})} sent")

    recent_ext = list(wf_app.find({"status": "external_ats"}).sort("applied_at", -1).limit(5))
    if recent_ext:
        print("  Latest External ATS Links:")
        for r in recent_ext:
            url = (r.get("message") or "").replace("External ATS:", "").strip()
            if not url.startswith("http"):
                url = r.get("apply_url", "")
            print(f"    • {r.get('company', '')} — {r.get('title', '')}: {url}")

    # ── 2. Naukri ────────────────────────────────────────────────
    nk_jobs = db["naukri_scraped_jobs"]
    nk_app = db["naukri_applied_jobs"]
    nk_em = db["naukri_extracted_emails"]
    nk_sent = db["naukri_sent_emails"]

    print("\n[Naukri]")
    print(f"  Scraped Jobs     : {nk_jobs.count_documents({})}")
    print(f"  Applied (Total)  : {nk_app.count_documents({'status': 'applied'})}"
          f" | 24h: {_count_window(nk_app, 'applied_at', {'status': 'applied'}, hours=24)}"
          f" | 7d: {_count_window(nk_app, 'applied_at', {'status': 'applied'}, days=7)}")
    print(f"  Ineligible / 404 : {nk_app.count_documents({'status': 'ineligible'})} ineligible"
          f" | {nk_app.count_documents({'status': 'closed'})} closed"
          f" | {nk_app.count_documents({'status': 'failed'})} failed")
    print(f"  External ATS     : {nk_app.count_documents({'status': 'external_ats'})}")
    print(f"  Cold Emails      : {nk_em.count_documents({})} found"
          f" | {nk_em.count_documents({'status': 'invalid'})} invalid"
          f" | {nk_sent.count_documents({})} sent")

    # ── 3. LinkedIn ──────────────────────────────────────────────
    li_posts = db[Config.MONGO_POSTS_COLLECTION]
    li_em = db[Config.MONGO_EMAILS_COLLECTION]
    li_sent = db[Config.MONGO_SENT_COLLECTION]
    li_resp = db[Config.MONGO_RESPONSES_COLLECTION]

    print("\n[LinkedIn]")
    print(f"  Scraped Posts    : {li_posts.count_documents({})}")
    print(f"  Emails Found     : {li_em.count_documents({})}"
          f" | Invalid/Bounced: {li_em.count_documents({'status': {'$in': ['invalid', 'invalid_mx', 'bounced']}})}")
    print(f"  Cold Emails Sent : {li_sent.count_documents({})}"
          f" | 24h: {_count_window(li_sent, 'sent_at', {}, hours=24)}"
          f" | 7d: {_count_window(li_sent, 'sent_at', {}, days=7)}")
    print(f"  Replies Logged   : {li_resp.count_documents({})}")

    # ── 4. Remote Radar (Worldwide Remote / Contract / Freelance) ─
    rr_jobs = db["rr_scraped_jobs"]
    rr_em = db["rr_extracted_emails"]
    rr_sent = db["rr_sent_emails"]
    print("\n[Remote Radar (Global Remote / Contract / Freelance)]")
    print(f"  Scraped Jobs     : {rr_jobs.count_documents({})}"
          f" | Eligible: {rr_jobs.count_documents({'eligible': True})}"
          f" | Contract/Freelance: {rr_jobs.count_documents({'eligible': True, 'job_type': {'$in': ['contract', 'freelance']}})}")
    print(f"  Cold Emails      : {rr_em.count_documents({})} found"
          f" | {rr_em.count_documents({'status': 'invalid'})} invalid"
          f" | {rr_sent.count_documents({})} sent")

    # ── 5. Naukrigulf (UAE / Dubai) ──────────────────────────────
    ng_jobs = db["ng_scraped_jobs"]
    ng_app = db["ng_applied_jobs"]
    ng_em = db["ng_extracted_emails"]
    ng_sent = db["ng_sent_emails"]
    print("\n[Naukrigulf (UAE / Dubai)]")
    print(f"  Scraped Jobs     : {ng_jobs.count_documents({})}")
    print(f"  Applied (Total)  : {ng_app.count_documents({'status': 'applied'})}"
          f" | 24h: {_count_window(ng_app, 'applied_at', {'status': 'applied'}, hours=24)}"
          f" | 7d: {_count_window(ng_app, 'applied_at', {'status': 'applied'}, days=7)}")
    print(f"  Ineligible / 404 : {ng_app.count_documents({'status': 'ineligible'})} ineligible"
          f" | {ng_app.count_documents({'status': 'closed'})} closed"
          f" | {ng_app.count_documents({'status': 'failed'})} failed")
    print(f"  External ATS     : {ng_app.count_documents({'status': 'external_ats'})}")
    print(f"  Cold Emails      : {ng_em.count_documents({})} found"
          f" | {ng_em.count_documents({'status': 'invalid'})} invalid"
          f" | {ng_sent.count_documents({})} sent")
    print("=" * 64)

    client.close()


if __name__ == "__main__":
    print_dashboard()
