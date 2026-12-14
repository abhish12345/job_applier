"""
naukri/tools/refresh_profile.py
─────────────────────────────────────────────────────────────────
Daily Naukri Profile Freshness Bumper.
Opens your Naukri profile using saved cookies, opens the Resume
Headline editor, and clicks Save (without changing content) so
Naukri updates your profile's "Last Updated" timestamp to Today,
boosting visibility in recruiter searches.

Usage:
    python naukri/tools/refresh_profile.py
"""

import sys
import time
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from naukri.config import NaukriConfig
from naukri.session.session_manager import get_authenticated_browser


def refresh_naukri_profile() -> bool:
    # Naukri's Akamai Bot Manager blocks headless Chrome with 403
    p, browser, context, page = get_authenticated_browser(headless=False)
    try:
        print("[Naukri Refresh] Opening profile page...")
        page.goto("https://www.naukri.com/mnjuser/profile", wait_until="domcontentloaded", timeout=30000)
        time.sleep(4)

        if "login" in page.url.lower() or "nlogin" in page.url.lower():
            print("[Naukri Refresh] ⚠️  Session expired — run `python naukri/tools/save_session.py` first.")
            return False

        # Locate Resume Headline edit icon (supports both legacy .edit and CSS-module styles_edit-icon__)
        edit_selectors = [
            "#lazyResumeHead [class*='edit']",
            "div:has-text('Resume headline') >> xpath=.. >> [class*='edit']",
            "[class*='resumeHeadline'] [class*='edit']",
            ".resumeHeadline [class*='edit']",
            "span[class*='edit-icon']",
        ]
        edit_btn = None
        for sel in edit_selectors:
            loc = page.locator(sel).first
            if loc.count() > 0 and loc.is_visible():
                edit_btn = loc
                break

        if not edit_btn:
            print("[Naukri Refresh] ⚠️  Could not locate Resume Headline edit button.")
            return False

        edit_btn.click()
        time.sleep(2)

        save_selectors = [
            "form[name='resumeHeadlineForm'] button[type='submit']",
            ".resumeHeadlineForm button:has-text('Save')",
            "div.lightbox button:has-text('Save')",
            "button:has-text('Save')",
        ]
        for sel in save_selectors:
            btn = page.locator(sel).first
            if btn.count() > 0 and btn.is_visible():
                btn.click()
                time.sleep(2)
                print("[Naukri Refresh] ✅ Profile Resume Headline re-saved — freshness bumped to Today!")
                return True

        print("[Naukri Refresh] ⚠️  Save button not found inside Resume Headline modal.")
        return False
    except Exception as e:
        print(f"[Naukri Refresh] ❌ Error: {e}")
        return False
    finally:
        try:
            browser.close()
        except Exception:
            pass
        try:
            p.stop()
        except Exception:
            pass


if __name__ == "__main__":
    refresh_naukri_profile()
