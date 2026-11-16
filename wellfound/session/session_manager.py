"""
wellfound/session/session_manager.py
Handles Wellfound login and session cookie persistence.
Uses stealth-mode Playwright to bypass DataDome anti-bot.
"""

import json
import time
import random
from pathlib import Path
from playwright.sync_api import sync_playwright, Page, BrowserContext

SESSION_FILE = Path(__file__).parent / "wf_cookies.json"
LOGIN_URL    = "https://wellfound.com/login"
HOME_URL     = "https://wellfound.com/jobs"


def _stealth_context(playwright, headless: bool = True):
    """Launch Chromium with anti-detection settings."""
    browser = playwright.chromium.launch(
        headless=headless,
        args=[
            "--disable-blink-features=AutomationControlled",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-web-security",
            "--lang=en-US",
        ]
    )
    context = browser.new_context(
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        viewport={"width": 1366, "height": 768},
        locale="en-US",
        timezone_id="Asia/Kolkata",
        extra_http_headers={"Accept-Language": "en-US,en;q=0.9"},
    )
    # Hide webdriver flag
    context.add_init_script("""
        Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
        window.chrome = { runtime: {} };
        Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3] });
        Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });
    """)
    return browser, context


def _save_cookies(context: BrowserContext):
    cookies = context.cookies()
    SESSION_FILE.write_text(json.dumps(cookies, indent=2))
    print(f"[WF Session] 💾 Cookies saved → {SESSION_FILE.name}")


def _load_cookies(context: BrowserContext) -> bool:
    if not SESSION_FILE.exists():
        return False
    try:
        cookies = json.loads(SESSION_FILE.read_text())
        context.add_cookies(cookies)
        print("[WF Session] ✅ Cookies loaded from saved session")
        return True
    except Exception:
        return False


def _is_logged_in(page: Page) -> bool:
    """Check if we're authenticated by looking for logged-in UI elements."""
    for attempt in range(2):
        try:
            page.goto(HOME_URL, wait_until="domcontentloaded", timeout=35000)
            time.sleep(3)
            # Logged-in: no /login link visible OR profile/avatar present
            avatar = page.query_selector(
                "[class*='avatar'], [class*='profile'], "
                "[class*='user-menu'], [aria-label*='profile'], "
                "[aria-label*='account'], [data-test='user-menu']"
            )
            login_btn = page.query_selector("a[href='/login'], a[href*='login']")
            if avatar is not None or login_btn is None:
                return True
        except Exception:
            time.sleep(2)
    return False


def _do_login(page: Page, email: str, password: str) -> bool:
    """Perform manual login via Wellfound login form."""
    print("[WF Session] 🔐 Attempting login...")
    try:
        page.goto(LOGIN_URL, wait_until="load", timeout=40000)
        time.sleep(random.uniform(3, 5))

        # ── Fill email ───────────────────────────────────────────
        # Wellfound uses React — try multiple possible selectors
        email_input = page.wait_for_selector(
            "input[id='user_email'], "
            "input[name='user[email]'], "
            "input[type='email'], "
            "input[placeholder*='Email'], "
            "input[placeholder*='email']",
            timeout=15000
        )
        email_input.click()
        time.sleep(0.5)
        email_input.fill("")          # clear first
        email_input.type(email, delay=80)   # type like a human
        time.sleep(random.uniform(0.8, 1.5))

        # ── Fill password ────────────────────────────────────────
        pass_input = page.wait_for_selector(
            "input[id='user_password'], "
            "input[name='user[password]'], "
            "input[type='password'], "
            "input[placeholder*='Password'], "
            "input[placeholder*='password']",
            timeout=10000
        )
        pass_input.click()
        time.sleep(0.5)
        pass_input.fill("")
        pass_input.type(password, delay=80)
        time.sleep(random.uniform(0.8, 1.5))

        # ── Submit ───────────────────────────────────────────────
        submit_btn = page.wait_for_selector(
            "input[type='submit'], "
            "button[type='submit'], "
            "button:has-text('Log in'), "
            "button:has-text('Sign in'), "
            "button:has-text('Continue')",
            timeout=10000
        )
        submit_btn.click()

        # Wait for navigation — Wellfound SPA never reaches "networkidle"
        # so just wait for URL to change away from /login
        try:
            page.wait_for_url(
                lambda url: "login" not in url and "wellfound.com" in url,
                timeout=25000
            )
        except Exception:
            # If URL didn't change, wait a bit and check manually
            time.sleep(5)

        time.sleep(3)

        if _is_logged_in(page):
            print("[WF Session] ✅ Login successful")
            return True
        else:
            print("[WF Session] ❌ Login failed — check credentials")
            print("[WF Session] 💡 Tip: Set WF_HEADLESS=false in .env to see the browser and debug")
            return False

    except Exception as e:
        print(f"[WF Session] ❌ Login error: {e}")
        print("[WF Session] 💡 Tip: Set WF_HEADLESS=false in .env to log in manually")
        return False


def _manual_login_wait(page: Page, context: BrowserContext) -> bool:
    """
    Open browser visibly and wait for user to log in manually.
    Used when automated login fails (CAPTCHA, 2FA, layout change).
    """
    print("\n[WF Session] 🖐  MANUAL LOGIN REQUIRED")
    print("[WF Session]    Browser opened — please log in to Wellfound manually.")
    print("[WF Session]    Waiting up to 120 seconds...")
    page.goto(LOGIN_URL, wait_until="load", timeout=40000)
    try:
        page.wait_for_url(
            lambda url: "login" not in url and "wellfound.com" in url,
            timeout=120000
        )
        time.sleep(3)
        _save_cookies(context)
        print("[WF Session] ✅ Manual login detected — cookies saved")
        return True
    except Exception:
        print("[WF Session] ❌ Manual login timed out")
        return False


def get_authenticated_browser(email: str, password: str, headless: bool = True):
    """
    Returns (playwright, browser, context, page) with active Wellfound session.
    Priority: saved cookies → auto login → manual login (headless=False only).
    """
    playwright = sync_playwright().start()
    browser, context = _stealth_context(playwright, headless=headless)
    page = context.new_page()

    # 1️⃣ Try saved cookies first
    if _load_cookies(context):
        if _is_logged_in(page):
            print("[WF Session] ✅ Session restored via saved cookies")
            return playwright, browser, context, page
        else:
            print("[WF Session] ⚠️  Saved cookies expired — logging in fresh...")

    # 2️⃣ Auto login
    if _do_login(page, email, password):
        _save_cookies(context)
        return playwright, browser, context, page

    # 3️⃣ Manual login fallback (only possible if browser is visible)
    if not headless:
        if _manual_login_wait(page, context):
            return playwright, browser, context, page
    else:
        print("\n[WF Session] 💡 Auto-login failed. Try:")
        print("   1. Set WF_HEADLESS=false in .env and run again to log in manually")
        print("   2. Check WELLFOUND_EMAIL and WELLFOUND_PASSWORD in .env")

    raise RuntimeError("[WF Session] Could not authenticate with Wellfound.")
