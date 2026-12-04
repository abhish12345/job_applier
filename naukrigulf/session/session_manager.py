"""
naukrigulf/session/session_manager.py
Manages Naukrigulf.com browser session cookies with anti-WAF visible Chrome setup.
"""

import json
from pathlib import Path
from playwright.sync_api import sync_playwright, BrowserContext

SESSION_DIR = Path(__file__).resolve().parent
SESSION_FILE = SESSION_DIR / "naukrigulf_cookies.json"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


def save_cookies(context: BrowserContext, path: Path = SESSION_FILE):
    path.parent.mkdir(parents=True, exist_ok=True)
    cookies = context.cookies()
    path.write_text(json.dumps(cookies, indent=2), encoding="utf-8")
    print(f"[NaukriGulf Session] 💾 Saved {len(cookies)} cookies to {path.name}")


def load_cookies(context: BrowserContext, path: Path = SESSION_FILE) -> bool:
    if not path.exists():
        return False
    try:
        cookies = json.loads(path.read_text(encoding="utf-8"))
        if cookies:
            context.add_cookies(cookies)
            print(f"[NaukriGulf Session] ✅ Loaded {len(cookies)} cookies from {path.name}")
            return True
    except Exception as e:
        print(f"[NaukriGulf Session] ⚠️ Error loading cookies: {e}")
    return False


def get_authenticated_browser(headless: bool = False):
    """Launch Chrome with saved Naukrigulf cookies and stealth settings."""
    playwright = sync_playwright().start()
    try:
        browser = playwright.chromium.launch(
            channel="chrome",
            headless=headless,
            args=["--disable-blink-features=AutomationControlled", "--window-size=1366,768"],
        )
    except Exception:
        browser = playwright.chromium.launch(
            headless=headless,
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
    load_cookies(context, SESSION_FILE)
    page = context.new_page()
    return playwright, browser, context, page
