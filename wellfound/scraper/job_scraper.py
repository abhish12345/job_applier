"""
wellfound/scraper/job_scraper.py
Scrapes Wellfound job listings using Apollo GraphQL cache from __NEXT_DATA__.

Structure confirmed from debug:
  __NEXT_DATA__.props.pageProps.apolloState.data  →  flat dict of Apollo cache objects
    Keys like "JobListingSearchResult:1922156"     →  full job details
    Keys like "StartupResult:8383094"              →  company + job refs
    Key  "ROOT_QUERY"                              →  search result refs (page 1 only)

Apply URL: https://wellfound.com/jobs/<id>-<slug>
Pagination: page param in URL → /role/r/<slug>?page=2 etc.
"""

import json
import time
import random
import re
from playwright.sync_api import Page

WELLFOUND_BASE = "https://wellfound.com"


# ─── Helpers ──────────────────────────────────────────────────────

def _extract_emails(text: str) -> list[str]:
    """Extract email addresses from text, stripping leading/trailing markdown and punctuation."""
    raw = re.findall(
        r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}", text
    )
    cleaned = []
    for e in raw:
        c = e.strip("._+-'\"`<>():;,").lower()
        if "@" in c and "." in c.split("@")[-1]:
            parts = c.split("@", 1)
            local = parts[0].strip("._+-")
            domain = parts[1].strip("._+-")
            if local and domain and "." in domain:
                cleaned.append(f"{local}@{domain}")
    return list(set(cleaned))


def _parse_experience(text: str) -> tuple[float, float]:
    """
    Extract minimum and maximum years of experience required from job text.
    Returns (min_exp, max_exp). If not specified, returns (0.0, 99.0).
    Scans for all mentions of experience, ranges, minimums, and plus notations.
    """
    if not text:
        return 0.0, 99.0
    text_lower = text.lower()
    first_line = text_lower.splitlines()[0] if text_lower.splitlines() else ""

    # Strip company-age / team-history mentions so "15+ years in business" isn't treated as candidate min exp
    cleaned_text = re.sub(
        r'(?:over|more than|with|nearly|almost)?\s*\d+(?:\.\d+)?\+?\s*(?:years?|yrs?)\s+'
        r'(?:of\s+)?(?:history|in business|in operation|industry heritage|combined experience|track record|legacy|building\b[^.\n]{0,20}\bcompany)',
        ' ',
        text_lower,
    )
    cleaned_text = re.sub(r'founded\s+\d+\s*(?:\+)?\s*(?:years?|yrs?)\s+ago', ' ', cleaned_text)

    # Check explicit 0-exp / new grad / fresher declarations (skip if title/text requires >= 3 years)
    has_senior_exp_mention = bool(re.search(r'(?<!\d)(?:[3-9]|1\d)\s*\+?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:[\w\s]{0,25})?(?:experience|exp)\b', cleaned_text))
    is_intern_title = bool(re.search(r'\b(?:intern|internship|trainee|fresher|new grad|entry[- ]level)\b', first_line))
    if is_intern_title:
        return 0.0, 2.0

    if not has_senior_exp_mention and any(k in cleaned_text for k in [
        "no experience required", "0 years", "no prior experience", "freshers welcome",
        "entry-level", "new grad", "0-1 year", "0–1 year", "0 to 1 year",
        "0-2 year", "0–2 year", "0 to 2 year"
    ]):
        m_fresh = re.search(r'0\s*[-–—to]+\s*(\d+(?:\.\d+)?)\s*(?:years?|yrs?)', cleaned_text)
        if m_fresh:
            return 0.0, float(m_fresh.group(1))
        return 0.0, 2.0

    candidates_min = []
    candidates_max = []

    # 1. Range patterns: e.g. "3-5 years", "2 to 4 yrs", "5 - 8 years of experience"
    for m in re.finditer(
        r'(?<!\d)(\d+(?:\.\d+)?)\s*(?:-|–|—|to)\s*(\d+(?:\.\d+)?)\s*(?:\+)?\s*(?:years?|yrs?)(?:\s+of)?(?:\s+[a-zA-Z\s]{0,30})?\s*(?:experience|exp|background)?',
        cleaned_text
    ):
        v1, v2 = float(m.group(1)), float(m.group(2))
        if 0 < v1 < 25 and 0 < v2 < 25:
            candidates_min.append(v1)
            candidates_max.append(v2)

    # 2. Minimum patterns: e.g. "minimum 4 years", "at least 5 years", "minimum of 3 yrs"
    for m in re.finditer(
        r'(?:minimum|min|at least)\s*(?:of\s*)?(\d+(?:\.\d+)?)\s*(?:\+)?\s*(?:years?|yrs?)(?:\s+of)?(?:\s+[a-zA-Z\s]{0,30})?\s*(?:experience|exp)?',
        cleaned_text
    ):
        v = float(m.group(1))
        if 0 < v < 25:
            candidates_min.append(v)
            candidates_max.append(v + 3.0)

    # 3. Plus patterns: e.g. "5+ years", "3+ yrs of experience", "4+ years in ML" (ensure not part of range)
    for m in re.finditer(
        r'(?<![-–—to\d])(\d+(?:\.\d+)?)\+\s*(?:years?|yrs?)(?:\s+of)?(?:\s+[a-zA-Z\s]{0,30})?\s*(?:experience|exp|background|working|in)?',
        cleaned_text
    ):
        v = float(m.group(1))
        if 0 < v < 25:
            candidates_min.append(v)
            candidates_max.append(v + 3.0)

    # 4. Phrase patterns: e.g. "5 years of software engineering experience" (ensure not part of range)
    for m in re.finditer(
        r'(?<![-–—to\d])(\d+(?:\.\d+)?)\s*(?:years?|yrs?)(?:\s+of)?(?:\s+[a-zA-Z\s]{0,30})\s*(?:experience|exp)\b',
        cleaned_text
    ):
        v = float(m.group(1))
        if 0 < v < 25:
            candidates_min.append(v)
            candidates_max.append(v)

    # 5. Labeled: "Experience: 4-6 years", "Experience: 5+ years"
    for m in re.finditer(
        r'(?:experience|exp)\s*:\s*(\d+(?:\.\d+)?)\s*(?:[-–—to]\s*(\d+(?:\.\d+)?))?\s*(?:\+)?\s*(?:years?|yrs?)?',
        cleaned_text
    ):
        v1 = float(m.group(1))
        v2 = float(m.group(2)) if m.group(2) else v1
        if 0 < v1 < 25 and 0 < v2 < 25:
            candidates_min.append(v1)
            candidates_max.append(v2)

    if candidates_min:
        overall_min = max(candidates_min)
        overall_max = max(candidates_max) if candidates_max else (overall_min + 3.0)
        return overall_min, overall_max

    return 0.0, 99.0


def _wait_for_react(page: Page, seconds: int = 8):
    """Wait for React/Apollo to hydrate, then scroll to trigger lazy load."""
    time.sleep(seconds)
    for _ in range(4):
        page.evaluate("window.scrollBy(0, 600)")
        time.sleep(random.uniform(1.2, 2.0))
    page.evaluate("window.scrollTo(0, 0)")
    time.sleep(1)


# ─── Apollo Cache Parser ──────────────────────────────────────────

def _parse_apollo_state(page: Page) -> list[dict]:
    """
    Extract all jobs from Wellfound's Apollo GraphQL cache in __NEXT_DATA__.

    The cache is a flat dict where:
      "JobListingSearchResult:1922156" → job details
      "StartupResult:8383094"          → company + list of job refs
    """
    try:
        raw = page.evaluate(
            "() => { const e = document.getElementById('__NEXT_DATA__'); "
            "return e ? e.textContent : null; }"
        )
        if not raw:
            return []

        data      = json.loads(raw)
        apollo    = (data.get("props", {})
                        .get("pageProps", {})
                        .get("apolloState", {})
                        .get("data", {}))
        if not apollo:
            return []

        # Build company lookup: StartupResult id → company info
        companies: dict[str, dict] = {}
        for key, val in apollo.items():
            if not key.startswith("StartupResult:"):
                continue
            sid = key.split(":", 1)[1]
            job_refs = [
                r.get("__ref", "") for r in val.get("highlightedJobListings", [])
            ]
            companies[sid] = {
                "name":     val.get("name", ""),
                "slug":     val.get("slug", ""),
                "size":     val.get("companySize", ""),
                "concept":  val.get("highConcept", ""),
                "job_refs": job_refs,     # e.g. ["JobListingSearchResult:1922156"]
            }

        # Build reverse map: job cache key → company
        job_to_company: dict[str, dict] = {}
        for sid, cinfo in companies.items():
            for ref in cinfo["job_refs"]:
                job_to_company[ref] = cinfo

        # Also map visible card age text ('8 months ago', '2 years ago') by job_id from DOM
        dom_ages = page.evaluate("""() => {
            const out = {};
            const ageRe = /^\\s*(?:posted\\s+|reposted\\s+)?(?:about\\s+|over\\s+|almost\\s+)?(\\d+|a|an)\\s+(day|week|month|year)s?\\s+ago\\s*$/i;
            for (const a of document.querySelectorAll('a[href*="/jobs/"]')) {
                const mId = (a.getAttribute('href') || '').match(/\\/jobs\\/(\\d+)/);
                if (!mId) continue;
                const row = a.closest('div[class*="styles_component"], li, div') || a.parentElement?.parentElement;
                if (!row) continue;
                for (const el of row.querySelectorAll('span, div, p, time')) {
                    const t = (el.innerText || '').trim();
                    if (t.length <= 35 && ageRe.test(t)) {
                        out[mId[1]] = t;
                        break;
                    }
                }
            }
            return out;
        }""") or {}

        # Extract all JobListingSearchResult objects
        jobs: list[dict] = []
        for key, val in apollo.items():
            if not key.startswith("JobListingSearchResult:"):
                continue

            jid     = str(val.get("id", key.split(":", 1)[1]))
            slug    = val.get("slug", "")
            title   = val.get("title", "")
            desc    = val.get("description", "") or ""
            comp    = val.get("compensation", "") or ""
            remote  = bool(val.get("remote", False))
            jtype   = val.get("jobType", "")
            locs    = val.get("locationNames", [])
            raw_live = val.get("liveAt") or val.get("postedAt") or val.get("createdAt")
            live_at = 0.0
            if isinstance(raw_live, (int, float)):
                live_at = float(raw_live) / 1000.0 if raw_live > 1e11 else float(raw_live)
            elif isinstance(raw_live, str) and raw_live.strip():
                try:
                    from datetime import datetime as _dt
                    live_at = _dt.fromisoformat(raw_live.strip().replace("Z", "+00:00")).timestamp()
                except Exception:
                    live_at = 0.0
            if live_at == 0.0 and jid in dom_ages:
                m_age = re.search(r"(\d+|a|an)\s+(day|week|month|year)s?\s+ago", dom_ages[jid].lower())
                if m_age:
                    qty = 1 if m_age.group(1) in ("a", "an") else int(m_age.group(1))
                    mult = {"day": 1, "week": 7, "month": 30, "year": 365}[m_age.group(2)]
                    import time as _time
                    live_at = _time.time() - (qty * mult * 86400)
            min_exp_raw = val.get("yearsExperienceMin")
            max_exp_raw = val.get("yearsExperienceMax")
            try:
                min_exp = float(min_exp_raw) if min_exp_raw is not None else 0.0
            except (ValueError, TypeError):
                min_exp = 0.0
            try:
                max_exp = float(max_exp_raw) if max_exp_raw is not None else 99.0
            except (ValueError, TypeError):
                max_exp = 99.0

            # Always parse text experience from title & description to catch requirements omitted in GraphQL
            parsed_min, parsed_max = _parse_experience(f"{title}\n{desc}")
            if parsed_min > 0.0:
                min_exp = max(min_exp, parsed_min)
            if parsed_max < 99.0:
                max_exp = min(max_exp, parsed_max)

            # Apply URL: wellfound.com/jobs/<id>-<slug>
            apply_url = f"{WELLFOUND_BASE}/jobs/{jid}-{slug}" if slug else f"{WELLFOUND_BASE}/jobs/{jid}"

            # Company info
            cinfo   = job_to_company.get(key, {})
            company = cinfo.get("name", "")

            # Extract emails from description
            emails = _extract_emails(desc)

            if title:
                jobs.append({
                    "job_id":      jid,
                    "title":       title,
                    "company":     company,
                    "company_size":cinfo.get("size", ""),
                    "description": desc,
                    "compensation":comp,
                    "location":    ", ".join(locs) if locs else "",
                    "remote":      remote,
                    "job_type":    jtype,
                    "apply_url":   apply_url,
                    "min_exp":     float(min_exp),
                    "max_exp":     float(max_exp),
                    "emails":      emails,
                    "live_at":     live_at,
                    "source":      "wellfound_apollo",
                })

        return jobs

    except Exception as e:
        print(f"[WF Scraper] Apollo parse error: {e}")
        return []


# ─── Paginated Role & Location Scraper ────────────────────────────

def _scrape_listing_pages(
    page: Page,
    base_path: str,
    label: str,
    check_role_redirect: bool = False,
    max_pages: int = 3,
) -> list[dict]:
    """
    Scrape multiple pages of a Wellfound role or location listing.
    base_path: e.g. '/role/r/machine-learning-engineer' or '/location/india'
    """
    all_jobs: list[dict] = []
    seen_ids: set        = set()

    for pg in range(1, max_pages + 1):
        url = f"{WELLFOUND_BASE}{base_path}" if pg == 1 else f"{WELLFOUND_BASE}{base_path}?page={pg}"
        print(f"[WF Scraper]   Page {pg}: {url}")
        try:
            page.goto(url, wait_until="load", timeout=40000)
            _wait_for_react(page, seconds=7)

            title_low = (page.title() or "").lower()
            if "404" in title_low or "page not found" in title_low:
                print(f"[WF Scraper]   ⚠️  Listing '{label}' returned 404 — skipping")
                break
            if check_role_redirect and "/role/" not in page.url:
                print(f"[WF Scraper]   ⚠️  Slug '{label}' redirected to {page.url} (generic feed) — skipping")
                break

            jobs = _parse_apollo_state(page)
            new  = [j for j in jobs if j["job_id"] not in seen_ids]
            seen_ids.update(j["job_id"] for j in new)
            all_jobs.extend(new)
            print(f"[WF Scraper]   → {len(new)} jobs on page {pg} ({len(all_jobs)} total)")

            if not new:
                break   # no more pages

        except Exception as e:
            print(f"[WF Scraper]   Page {pg} error: {e}")
            break

        time.sleep(random.uniform(2, 4))

    return all_jobs


# ─── Main Entry Point ─────────────────────────────────────────────

def scrape_wellfound_jobs(
    page: Page,
    role_slugs: list[str],
    location_slug: str = "",     # Comma-separated locations e.g. "india,bangalore,noida,remote"
    max_per_role: int = 60,      # jobs per role/location (3 pages × 20)
) -> list[dict]:
    """
    Scrape Wellfound jobs for all given role slugs and India/city location feeds.
    Returns deduplicated list of job dicts with full descriptions.
    """
    all_jobs: list[dict] = []
    seen_ids: set        = set()
    max_pages = max(1, min(3, max_per_role // 20))

    def _collect(jobs: list[dict], tag: str):
        new_count = 0
        for j in jobs:
            jid = j.get("job_id", "")
            if jid and jid not in seen_ids:
                seen_ids.add(jid)
                j["role_slug"] = tag
                if j["min_exp"] == 0 and j["max_exp"] == 99 and j.get("description"):
                    j["min_exp"], j["max_exp"] = _parse_experience(j["description"])
                all_jobs.append(j)
                new_count += 1
        status = "📌" if new_count else "⚠️ "
        print(f"[WF Scraper] {status} {new_count} unique jobs added from '{tag}'")

    for slug in role_slugs:
        print(f"\n[WF Scraper] Scraping role: '{slug}'")
        jobs = _scrape_listing_pages(
            page, f"/role/r/{slug}", slug,
            check_role_redirect=(slug != "remote"), max_pages=max_pages,
        )
        _collect(jobs, slug)
        time.sleep(random.uniform(2, 3))

    loc_slugs = [l.strip().lower() for l in (location_slug or "").split(",") if l.strip()]
    for loc in loc_slugs:
        if loc == "remote":
            continue  # /role/r/<slug> feeds already cover remote jobs
        print(f"\n[WF Scraper] Scraping location: '{loc}'")
        jobs = _scrape_listing_pages(
            page, f"/location/{loc}", f"location:{loc}",
            check_role_redirect=False, max_pages=max_pages,
        )
        _collect(jobs, f"location:{loc}")
        time.sleep(random.uniform(2, 3))

    print(f"\n[WF Scraper] Total: {len(all_jobs)} jobs across {len(role_slugs)} roles + {len([l for l in loc_slugs if l != 'remote'])} locations")
    return all_jobs
