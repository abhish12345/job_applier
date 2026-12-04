"""
naukrigulf/scraper/job_scraper.py
Scrapes job listings from Naukrigulf.com using an authenticated Chrome session.
"""

import re
import time
import random
from playwright.sync_api import Page


def _parse_exp_from_text_or_url(text: str, url: str) -> tuple[float, float]:
    for src in (text, url):
        m = re.search(r"(\d+)\s*(?:to|-)\s*(\d+)\s*(?:year|yr)", src.lower())
        if m:
            return float(m.group(1)), float(m.group(2))
        m_plus = re.search(r"(\d+)\s*\+?\s*(?:year|yr)", src.lower())
        if m_plus:
            v = float(m_plus.group(1))
            return v, v + 3.0
    return 0.0, 99.0


def _build_search_url(keyword: str, location: str, page_num: int = 1) -> str:
    kw_slug = re.sub(r"[^a-z0-9]+", "-", keyword.lower()).strip("-")
    loc_slug = re.sub(r"[^a-z0-9]+", "-", location.lower()).strip("-")
    base = f"https://www.naukrigulf.com/{kw_slug}-jobs-in-{loc_slug}" if loc_slug else f"https://www.naukrigulf.com/{kw_slug}-jobs"
    if page_num > 1:
        base = f"{base}-{page_num}"
    return f"{base}?sort=date"


def scrape_naukrigulf_jobs(
    page: Page,
    keywords: list[str],
    locations: list[str],
    pages_per_search: int = 2,
) -> list[dict]:
    """Scrape Naukrigulf job cards across configured keywords and UAE locations."""
    all_jobs: dict[str, dict] = {}

    for kw in keywords:
        for loc in locations:
            for pno in range(1, pages_per_search + 1):
                url = _build_search_url(kw, loc, pno)
                print(f"[NaukriGulf Scraper] 🔍 '{kw}' in '{loc}' (p{pno}): {url}")
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=35000)
                    time.sleep(random.uniform(2.5, 4.0))
                except Exception as e:
                    print(f"[NaukriGulf Scraper] ⚠️ Navigation error: {e}")
                    continue

                body_txt = ""
                try:
                    body_txt = page.locator("body").inner_text(timeout=3000)
                except Exception:
                    pass
                if "oops! something went wrong" in body_txt.lower():
                    print(f"[NaukriGulf Scraper] ⚠️ Search unavailable for '{kw}' in '{loc}'")
                    break

                cards = page.evaluate("""() => {
                    const out = [];
                    const seen = new Set();
                    for (const a of document.querySelectorAll('a.info-position, a[href*="-jid-"]')) {
                        const href = a.href || a.getAttribute('href') || '';
                        const mId = href.match(/-jid-(\\d+)/);
                        if (!mId || seen.has(mId[1])) continue;
                        seen.add(mId[1]);

                        const card = a.closest('div.ng-box, article, li, div[class*="srp"], div[class*="tuple"]') || a.parentElement?.parentElement;
                        const cardText = card ? (card.innerText || '') : (a.innerText || '');
                        const lines = cardText.split('\\n').map(x => x.trim()).filter(Boolean);

                        const rawLinkLines = (a.innerText || '').split('\\n').map(x => x.trim()).filter(Boolean);
                        const title = rawLinkLines[0] || lines[0] || '';
                        const company = rawLinkLines[1] || (lines[1] && !/year|dubai|uae|abu dhabi/i.test(lines[1]) ? lines[1] : '');

                        const expMatch = cardText.match(/\\d+\\s*(?:-|to)\\s*\\d+\\s*years?/i);
                        const locMatch = cardText.match(/(?:Dubai|Abu Dhabi|Sharjah|United Arab Emirates|UAE|Remote)[^\\n]*/i);
                        const dateMatch = cardText.match(/(?:Posted on\\s+\\d{1,2}\\s+[A-Za-z]{3}|Just now|Today|\\d+\\+?\\s*days?\\s*ago)/i);

                        out.push({
                            job_id:      mId[1],
                            title:       title,
                            company:     company,
                            apply_url:   href.startsWith('http') ? href : ('https://www.naukrigulf.com' + href),
                            exp_text:    expMatch ? expMatch[0] : '',
                            location:    locMatch ? locMatch[0] : 'UAE',
                            posted_date: dateMatch ? dateMatch[0] : '',
                            description: cardText.slice(0, 1500),
                        });
                    }
                    return out;
                }""") or []

                print(f"[NaukriGulf Scraper]   → {len(cards)} jobs found")
                if not cards:
                    break

                for c in cards:
                    jid = c["job_id"]
                    if jid not in all_jobs:
                        min_e, max_e = _parse_exp_from_text_or_url(c.get("exp_text", ""), c.get("apply_url", ""))
                        c["min_exp"] = min_e
                        c["max_exp"] = max_e
                        all_jobs[jid] = c

    print(f"[NaukriGulf Scraper] 📌 Total unique jobs scraped: {len(all_jobs)}")
    return list(all_jobs.values())
