"""
tools/export_external_ats.py
─────────────────────────────────────────────────────────────────
Exports External ATS job links (Naukri + Wellfound) into a
prioritized CSV sorted newest-first for fast manual submission.

Usage:
    python tools/export_external_ats.py
"""

import csv
import sys
from datetime import datetime
from pathlib import Path
from pymongo import MongoClient

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import Config

EXPORT_DIR = ROOT / "exports"
EXPORT_CSV = EXPORT_DIR / "external_ats_jobs.csv"


def _extract_url(doc: dict) -> str:
    msg = (doc.get("message") or "").strip()
    if msg.startswith("External ATS:"):
        candidate = msg.replace("External ATS:", "", 1).strip()
        if candidate.startswith("http"):
            return candidate
    return (doc.get("apply_url") or "").strip()


def export_external_ats(top_preview: int = 20) -> Path:
    client = MongoClient(Config.MONGO_URI, serverSelectionTimeoutMS=5000)
    db = client[Config.MONGO_DB]

    rows: list[dict] = []
    seen_urls: set[str] = set()

    for platform, col_name in [("Wellfound", "wf_applied_jobs"), ("Naukri", "naukri_applied_jobs")]:
        cursor = db[col_name].find({"status": "external_ats"}).sort("applied_at", -1)
        for doc in cursor:
            url = _extract_url(doc)
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            applied_at = doc.get("applied_at")
            ts_str = applied_at.strftime("%Y-%m-%d %H:%M") if isinstance(applied_at, datetime) else str(applied_at or "")
            rows.append({
                "platform": platform,
                "company": (doc.get("company") or "").strip(),
                "title": (doc.get("title") or "").strip(),
                "url": url,
                "applied_at": ts_str,
            })

    rows.sort(key=lambda r: r["applied_at"], reverse=True)
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    with open(EXPORT_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["platform", "company", "title", "url", "applied_at"])
        writer.writeheader()
        writer.writerows(rows)

    client.close()

    wf_count = sum(1 for r in rows if r["platform"] == "Wellfound")
    nk_count = sum(1 for r in rows if r["platform"] == "Naukri")
    print("=" * 68)
    print(f"  🔗 EXTERNAL ATS EXPORT COMPLETE → {EXPORT_CSV}")
    print(f"  Total Unique Links: {len(rows)} (Wellfound: {wf_count} | Naukri: {nk_count})")
    print("=" * 68)
    for idx, r in enumerate(rows[:top_preview], 1):
        print(f"  {idx:2d}. [{r['platform']}] {r['company']} — {r['title']}")
        print(f"      {r['url']}")

    return EXPORT_CSV


if __name__ == "__main__":
    export_external_ats()
