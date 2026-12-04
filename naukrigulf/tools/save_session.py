"""
naukrigulf/tools/save_session.py
One-time interactive manual login for Naukrigulf.com.
Saves session cookies to naukrigulf/session/naukrigulf_cookies.json.

Usage:
    python naukrigulf/tools/save_session.py
"""

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright
from naukrigulf.session.session_manager import save_cookies, SESSION_FILE, USER_AGENT

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def login_interactively():
    print("=" * 60)
    print("🔑 NAUKRIGULF.COM MANUAL LOGIN & SESSION SAVER")
    print("=" * 60)
    print("1. A visible Chrome browser will open at Naukrigulf login.")
    print("2. Log in with your Email/Password or OTP.")
    print("3. Once your dashboard/profile loads, cookies will save automatically.")
    print("=" * 60)

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(
                channel="chrome",
                headless=False,
                args=["--disable-blink-features=AutomationControlled", "--window-size=1366,768"],
            )
        except Exception:
            browser = p.chromium.launch(
                headless=False,
                args=["--disable-blink-features=AutomationControlled", "--window-size=1366,768"],
            )

        context = browser.new_context(
            user_agent=USER_AGENT,
            viewport={"width": 1366, "height": 768},
            locale="en-US",
            timezone_id="Asia/Dubai",
        )
        context.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
            window.navigator.chrome = { runtime: {} };
        """)
        page = context.new_page()

        print("\n[NaukriGulf] Opening Naukrigulf homepage...")
        page.goto("https://www.naukrigulf.com/", wait_until="domcontentloaded", timeout=45000)
        time.sleep(2)
        try:
            login_btn = page.query_selector("a:has-text('LOGIN'), button:has-text('LOGIN'), a:has-text('Login'), button:has-text('Login')")
            if login_btn:
                login_btn.click()
                time.sleep(2)
        except Exception:
            pass

        print("\n👉 Please complete login in the browser window now...")
        logged_in = False
        start_time = time.time()
        while time.time() - start_time < 300:
            url = (page.url or "").lower()
            if any(k in url for k in ("myprofile", "mnjuser", "homepage", "dashboard")) and "login" not in url:
                logged_in = True
                break
            try:
                profile_el = page.query_selector(
                    "a[href*='myprofile'], a[href*='logout'], .user-name, [class*='profile'], [class*='user-info']"
                )
            except Exception:
                profile_el = None
            if profile_el and "login" not in url:
                logged_in = True
                break
            time.sleep(2)

        if logged_in:
            time.sleep(3)
            save_cookies(context, SESSION_FILE)
            print("\n✅ Naukrigulf session saved! You can close or let the browser close.")
        else:
            print("\n⚠️ Login timed out after 5 minutes. Please re-run and try again.")

        browser.close()


if __name__ == "__main__":
    login_interactively()
