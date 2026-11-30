"""
remote_radar/scraper/feed_fetcher.py
Fetches jobs directly from verified Startup ATS public JSON APIs + HN Hiring:
  1. Ashby      (api.ashbyhq.com/posting-api/job-board/<slug>)
  2. Greenhouse (boards-api.greenhouse.io/v1/boards/<slug>/jobs?content=true)
  3. Lever      (api.lever.co/v0/postings/<slug>?mode=json)
  4. HN Hiring  (hn.algolia.com — monthly "Ask HN: Who is hiring?" thread for founder emails)
"""

import html
import re
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed
from wellfound.scraper.job_scraper import _extract_emails, _parse_experience

HEADERS = {"User-Agent": "StartupATSRadar/1.0 (+https://github.com/abhish12345)"}

INDIA_LOC_TERMS = (
    "india", "bengaluru", "bangalore", "noida", "gurgaon", "gurugram",
    "hyderabad", "pune", "mumbai", "chennai", "delhi", "ncr", "kolkata",
)

GLOBAL_REMOTE_TERMS = (
    "worldwide", "anywhere", "global", "everywhere", "remote anywhere",
    "100% remote", "international", "all countries", "apac", "asia",
)

VISA_SPONSOR_PATTERNS = (
    r"\bvisa\s+sponsorship\b",
    r"\bsponsor(?:ing|ship)?\s+(?:work\s+)?visas?\b",
    r"\brelocation\s+(?:assistance|support|package|provided|available)\b",
    r"\bwill\s+sponsor\b",
    r"\bh-?1b\s+sponsorship\b",
    r"\bwork\s+permit\s+sponsorship\b",
)

NO_VISA_PATTERNS = (
    r"\bdoes not\s+(?:offer|provide|support)\s+(?:visa\s+)?sponsorship\b",
    r"\bunable to\s+(?:offer|provide|sponsor)\s+(?:visa|sponsorship)\b",
    r"\bcannot\s+(?:offer|provide|sponsor)\s+(?:visa|sponsorship)\b",
    r"\bno\s+(?:visa\s+)?sponsorship\b",
    r"\bwithout\s+(?:visa\s+)?sponsorship\b",
    r"\b(?:u\.?s\.?|united states)\s+citizens?\s+only\b",
    r"\bmust be a\s+(?:u\.?s\.?|united states)\s+citizen\b",
    r"\bsecurity\s+clearance\b",
    r"\bpolygraph\b",
    r"\bmust\s+reside\s+in\s+(?:the\s+)?(?:us|u\.s\.|united states|uk|canada|eu|europe)\b",
)

RESTRICTED_REGIONS = (
    "usa only", "us only", "u.s. only", "united states", "us-only", "north america",
    "canada", "uk only", "united kingdom", "europe", "eu only", "emea", "latam",
    "latin america", "americas", "germany", "france", "australia", "philippines",
    "mexico", "brazil", "argentina", "colombia", "poland", "spain", "netherlands",
    "ireland", "switzerland", "berlin", "london", "san francisco", "new york",
    "seattle", "austin", "boston", "est only", "pst only", "cet only", "(eu)", "(eea)",
)

IGNORED_EMAIL_PREFIXES = (
    "privacy@", "security@", "securityreporting@", "legal@", "abuse@",
    "noreply@", "no-reply@", "donotreply@", "support@", "dmca@", "compliance@",
    "accommodations@", "accommodation@", "accessibility@", "disability@",
    "eeo@", "gdpr@", "dpo@", "press@", "media@",
)


def _clean_html(raw: str) -> str:
    if not raw:
        return ""
    text = html.unescape(raw)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</p>|</div>|</li>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"[ \t]+", " ", text).strip()


def _normalize_job_type(raw_type: str, text: str = "") -> str:
    t = f"{raw_type} {text[:300]}".lower()
    if "freelance" in t:
        return "freelance"
    if "contract" in t or "contractor" in t or "b2b" in t:
        return "contract"
    if "part_time" in t or "part-time" in t or "part time" in t:
        return "part_time"
    if "intern" in t:
        return "internship"
    return "full_time"


def check_eligibility(location_str: str, desc_text: str = "", is_remote: bool = False) -> tuple[bool, str]:
    """
    Eligible if:
      1) Anywhere in India (ready to relocate)
      2) Worldwide / Anywhere Remote (no strict US/EU-only geo-lock)
      3) Outside India WITH explicit visa sponsorship / relocation assistance
    """
    loc_low = (location_str or "").strip().lower()
    desc_low = (desc_text or "")[:3000].lower()
    combined = f"{loc_low} {desc_low}"

    # Hard blockers always fail
    for pat in NO_VISA_PATTERNS:
        if re.search(pat, combined):
            return False, "No sponsorship / citizenship / clearance blocker"

    # 1. Anywhere in India (onsite, hybrid, or remote)
    if any(ind in loc_low for ind in INDIA_LOC_TERMS):
        return True, "India (Relocation Ready)"

    # 2. Explicit Worldwide / Anywhere Remote
    if any(g in loc_low for g in GLOBAL_REMOTE_TERMS):
        return True, "Worldwide Remote"

    # 3. Outside India with Visa Sponsorship / Relocation Support
    if any(re.search(pat, desc_low) for pat in VISA_SPONSOR_PATTERNS):
        return True, "Visa Sponsorship / Relocation"

    # 4. Generic 'Remote' without restricted country/region lock
    if (is_remote or "remote" in loc_low) and not (
        any(r in loc_low for r in RESTRICTED_REGIONS)
        or re.search(r"\b(?:usa|us|u\.s\.|uk|eea|eu)\b", loc_low)
    ):
        return True, "Remote (Unrestricted)"

    return False, f"Outside India without visa sponsorship ({location_str})"


def _make_record(
    job_id: str,
    source: str,
    ats_type: str,
    title: str,
    company: str,
    job_type: str,
    location: str,
    desc: str,
    apply_url: str,
    posted_at: str = "",
    is_remote: bool = False,
) -> dict:
    clean_desc = _clean_html(desc)
    min_exp, max_exp = _parse_experience(f"{title}\n{clean_desc}")
    emails = [
        e for e in _extract_emails(clean_desc)
        if not any(e.lower().startswith(p) for p in IGNORED_EMAIL_PREFIXES)
    ]
    eligible, elig_reason = check_eligibility(location, clean_desc, is_remote=is_remote)
    return {
        "job_id":             job_id,
        "source":             source,
        "ats_type":           ats_type,
        "title":              title.strip(),
        "company":            company.strip(),
        "job_type":           _normalize_job_type(job_type, clean_desc),
        "location":           location.strip() or ("Remote" if is_remote else "Global"),
        "description":        clean_desc,
        "apply_url":          apply_url.strip(),
        "emails":             emails,
        "min_exp":            float(min_exp),
        "max_exp":            float(max_exp),
        "posted_at":          str(posted_at or ""),
        "eligible":           eligible,
        "eligibility_reason": elig_reason,
    }


def _fetch_one_ashby(slug: str) -> list[dict]:
    jobs: list[dict] = []
    try:
        r = requests.get(
            f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true",
            headers=HEADERS,
            timeout=15,
        )
        if r.status_code != 200:
            return []
        company = slug.replace("-", " ").title()
        for j in (r.json().get("jobs") or []):
            jid = str(j.get("id") or "")
            if not jid:
                continue
            loc = j.get("location") or ("Remote" if j.get("isRemote") else "")
            desc = j.get("descriptionPlain") or j.get("descriptionHtml") or ""
            apply_url = j.get("applyUrl") or j.get("jobUrl") or f"https://jobs.ashbyhq.com/{slug}/{jid}/application"
            jobs.append(_make_record(
                job_id=f"ab_{slug}_{jid[:18]}",
                source=f"Ashby ({company})",
                ats_type="ashby",
                title=j.get("title") or "",
                company=company,
                job_type=j.get("employmentType") or "",
                location=loc,
                desc=desc,
                apply_url=apply_url,
                posted_at=j.get("publishedAt") or "",
                is_remote=bool(j.get("isRemote", False)),
            ))
    except Exception:
        pass
    return jobs


def fetch_ashby(slugs: list[str]) -> list[dict]:
    all_jobs: list[dict] = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = [pool.submit(_fetch_one_ashby, s) for s in slugs]
        for fut in as_completed(futs):
            all_jobs.extend(fut.result())
    return all_jobs


def _fetch_one_greenhouse(slug: str) -> list[dict]:
    jobs: list[dict] = []
    try:
        r = requests.get(
            f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true",
            headers=HEADERS,
            timeout=15,
        )
        if r.status_code != 200:
            return []
        company = slug.replace("-", " ").title()
        for j in (r.json().get("jobs") or []):
            jid = str(j.get("id") or "")
            if not jid:
                continue
            loc = (j.get("location") or {}).get("name") or ""
            apply_url = j.get("absolute_url") or f"https://boards.greenhouse.io/{slug}/jobs/{jid}"
            jobs.append(_make_record(
                job_id=f"gh_{slug}_{jid}",
                source=f"Greenhouse ({company})",
                ats_type="greenhouse",
                title=j.get("title") or "",
                company=company,
                job_type="",
                location=loc,
                desc=j.get("content") or "",
                apply_url=apply_url,
                posted_at=j.get("updated_at") or j.get("first_published") or "",
                is_remote="remote" in loc.lower(),
            ))
    except Exception:
        pass
    return jobs


def fetch_greenhouse(slugs: list[str]) -> list[dict]:
    all_jobs: list[dict] = []
    with ThreadPoolExecutor(max_workers=5) as pool:
        futs = [pool.submit(_fetch_one_greenhouse, s) for s in slugs]
        for fut in as_completed(futs):
            all_jobs.extend(fut.result())
    return all_jobs


def _fetch_one_lever(slug: str) -> list[dict]:
    jobs: list[dict] = []
    try:
        r = requests.get(
            f"https://api.lever.co/v0/postings/{slug}?mode=json",
            headers=HEADERS,
            timeout=15,
        )
        if r.status_code != 200:
            return []
        company = slug.replace("-", " ").title()
        for j in (r.json() or []):
            jid = str(j.get("id") or "")
            if not jid:
                continue
            cats = j.get("categories") or {}
            loc = cats.get("location") or ""
            jtype = cats.get("commitment") or ""
            desc = j.get("descriptionPlain") or j.get("description") or ""
            lists_text = "\n".join(
                f"{lst.get('text', '')}\n{lst.get('content', '')}"
                for lst in (j.get("lists") or [])
            )
            apply_url = j.get("applyUrl") or j.get("hostedUrl") or f"https://jobs.lever.co/{slug}/{jid}/apply"
            jobs.append(_make_record(
                job_id=f"lv_{slug}_{jid[:18]}",
                source=f"Lever ({company})",
                ats_type="lever",
                title=j.get("text") or "",
                company=company,
                job_type=jtype,
                location=loc,
                desc=f"{desc}\n{lists_text}",
                apply_url=apply_url,
                posted_at=str(j.get("createdAt") or ""),
                is_remote=j.get("workplaceType") == "remote" or "remote" in loc.lower(),
            ))
    except Exception:
        pass
    return jobs


def fetch_lever(slugs: list[str]) -> list[dict]:
    all_jobs: list[dict] = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = [pool.submit(_fetch_one_lever, s) for s in slugs]
        for fut in as_completed(futs):
            all_jobs.extend(fut.result())
    return all_jobs


def fetch_hn_hiring() -> list[dict]:
    """Fetch latest Hacker News 'Ask HN: Who is hiring?' comments for direct founder emails."""
    jobs: list[dict] = []
    try:
        s = requests.get(
            "https://hn.algolia.com/api/v1/search_by_date",
            params={"query": "Ask HN: Who is hiring", "tags": "story,author_whoishiring", "hitsPerPage": 2},
            headers=HEADERS,
            timeout=15,
        )
        s.raise_for_status()
        hits = s.json().get("hits") or []
        if not hits:
            return []
        story_id = hits[0].get("objectID")
        item = requests.get(f"https://hn.algolia.com/api/v1/items/{story_id}", headers=HEADERS, timeout=20)
        item.raise_for_status()
        for child in (item.json().get("children") or [])[:250]:
            raw_text = child.get("text") or ""
            clean_text = _clean_html(raw_text)
            if len(clean_text) < 50:
                continue
            first_line = clean_text.splitlines()[0]
            parts = [p.strip() for p in first_line.split("|") if p.strip()]
            company = parts[0][:60] if parts else "HN Startup"
            raw_title = parts[1] if len(parts) > 1 else first_line
            title = re.split(r"https?://|\$|£", raw_title)[0].strip(" -·|")[:90] or raw_title[:90]
            has_remote = "remote" in first_line.lower() or "remote" in clean_text[:300].lower()
            loc = next(
                (p for p in parts[1:] if any(k in p.lower() for k in ("remote", "india", "worldwide", "anywhere", "us", "eu", "uk"))),
                "Remote" if has_remote else "Onsite",
            )
            if not has_remote and "india" not in clean_text[:300].lower():
                loc = "Onsite (US/EU)"
            cid = child.get("id")
            url_match = re.search(r"https?://[^\s<>\"']+", clean_text)
            apply_url = url_match.group(0) if url_match else f"https://news.ycombinator.com/item?id={cid}"
            jobs.append(_make_record(
                job_id=f"hn_{cid}",
                source="HN Hiring",
                ats_type="hn_hiring",
                title=title,
                company=company,
                job_type=first_line,
                location=loc,
                desc=clean_text,
                apply_url=apply_url,
                posted_at=child.get("created_at", ""),
                is_remote=has_remote,
            ))
    except Exception as e:
        print(f"[ATS Fetch] HN Hiring error: {e}")
    return jobs


def fetch_all_ats_feeds(config) -> list[dict]:
    all_jobs: list[dict] = []
    sources = {s.lower().strip() for s in config.SOURCES}
    if "ashby" in sources and config.ASHBY_SLUGS:
        batch = fetch_ashby(config.ASHBY_SLUGS)
        print(f"[ATS Fetch] ashby      ({len(config.ASHBY_SLUGS):2d} boards) → {len(batch)} jobs")
        all_jobs.extend(batch)
    if "greenhouse" in sources and config.GREENHOUSE_SLUGS:
        batch = fetch_greenhouse(config.GREENHOUSE_SLUGS)
        print(f"[ATS Fetch] greenhouse ({len(config.GREENHOUSE_SLUGS):2d} boards) → {len(batch)} jobs")
        all_jobs.extend(batch)
    if "lever" in sources and config.LEVER_SLUGS:
        batch = fetch_lever(config.LEVER_SLUGS)
        print(f"[ATS Fetch] lever      ({len(config.LEVER_SLUGS):2d} boards) → {len(batch)} jobs")
        all_jobs.extend(batch)
    if "hn_hiring" in sources:
        batch = fetch_hn_hiring()
        print(f"[ATS Fetch] hn_hiring  (founder emails) → {len(batch)} listings")
        all_jobs.extend(batch)
    return all_jobs
