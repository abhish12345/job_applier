"""
One-click sync script:
Reconciles MongoDB's wf_applied_jobs with actual applications on Wellfound.
Keeps genuine applied jobs, removes false positives so they can be applied to properly.
"""
import json
import time
import re
from datetime import datetime, timezone
from pathlib import Path
from pymongo import MongoClient
from playwright.sync_api import sync_playwright

SESSION_FILE = Path(__file__).resolve().parent.parent / "session" / "wf_cookies.json"

client = MongoClient("mongodb://localhost:27017")
db = client["linkedin_scraper"]
col = db["wf_applied_jobs"]
jobs_col = db["wf_scraped_jobs"]

print("[Sync] Connecting to Wellfound to fetch actual applied list...")
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    ctx = browser.new_context()
    ctx.add_cookies(json.loads(SESSION_FILE.read_text()))
    page = ctx.new_page()
    page.goto("https://wellfound.com/jobs/applications", wait_until="domcontentloaded", timeout=40000)
    time.sleep(5)

    # Scroll down to load all application cards
    prev_count = 0
    for _ in range(15):
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        time.sleep(1.5)
        count = page.evaluate("() => document.querySelectorAll(\"a[href*='/jobs/applications/'], a[href*='/jobs/']\").length")
        if count == prev_count and count > 0:
            break
        prev_count = count

    apps = page.evaluate("""() => {
        const list = [];
        for (const a of document.querySelectorAll("a[href*='/jobs/applications/'], a[href*='/jobs/']")) {
            list.push({
                href: a.href || '',
                text: (a.innerText || '').trim()
            });
        }
        return list;
    }""")
    browser.close()

real_applied_map: dict[str, dict] = {}
for item in apps:
    href = item.get("href", "")
    m = re.search(r'/jobs/applications/\d+-(\d+)', href) or re.search(r'/jobs/(\d+)(?:-|$)', href)
    if m:
        jid = m.group(1)
        real_applied_map[jid] = item

real_applied_job_ids = set(real_applied_map.keys())
print(f"[Sync] Found {len(real_applied_job_ids)} genuinely applied jobs on Wellfound.")

# 1. Remove false positives from MongoDB
mongo_applied = list(col.find({"status": "applied"}))
print(f"[Sync] MongoDB currently has {len(mongo_applied)} jobs marked as 'applied'.")

removed_count = 0
kept_count = 0
mongo_ids = set()

for doc in mongo_applied:
    jid = doc.get("job_id", "")
    if jid in real_applied_job_ids:
        kept_count += 1
        mongo_ids.add(jid)
    else:
        col.delete_one({"_id": doc["_id"]})
        removed_count += 1

# 2. Backfill manual Wellfound applications missing from MongoDB
backfilled_count = 0
for jid in real_applied_job_ids - mongo_ids:
    existing = col.find_one({"job_id": jid})
    if existing and existing.get("status") == "applied":
        continue
    job_meta = jobs_col.find_one({"job_id": jid}) or {}
    col.update_one(
        {"job_id": jid},
        {"$set": {
            "job_id": jid,
            "title": job_meta.get("title") or real_applied_map[jid].get("text", ""),
            "company": job_meta.get("company", ""),
            "apply_url": job_meta.get("apply_url", f"https://wellfound.com/jobs/{jid}"),
            "status": "applied",
            "message": "Synced from live Wellfound applications dashboard",
            "applied_at": datetime.now(timezone.utc),
        }},
        upsert=True,
    )
    backfilled_count += 1

print(f"\n[Sync] 🏁 Two-Way Sync Complete:")
print(f"   ✅ Kept {kept_count} genuinely applied jobs in MongoDB.")
print(f"   🧹 Removed {removed_count} false positives from MongoDB for retry.")
print(f"   ➕ Backfilled {backfilled_count} manual Wellfound applications into MongoDB.")
print(f"   📊 Current applied count in MongoDB: {col.count_documents({'status': 'applied'})}")
