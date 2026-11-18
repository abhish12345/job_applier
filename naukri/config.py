"""
naukri/config.py
Configuration for the Naukri Job Application Automator.
Reads from the shared .env at the project root.
"""

import os
import sys
from pathlib import Path
from dotenv import load_dotenv

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# Load shared root .env
_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(_ROOT / ".env", override=True)


def _bool(key: str, default: bool = True) -> bool:
    return os.getenv(key, str(default)).strip().lower() in ("true", "1", "yes")


def _int(key: str, default: int = 0) -> int:
    try:
        return int(os.getenv(key, str(default)))
    except ValueError:
        return default


def _list(key: str, default: str = "") -> list[str]:
    raw = os.getenv(key, default).strip()
    return [x.strip() for x in raw.split(",") if x.strip()] if raw else []


class NaukriConfig:
    # ── Naukri Credentials ───────────────────────────────────────
    EMAIL    = os.getenv("NAUKRI_EMAIL", "")
    PASSWORD = os.getenv("NAUKRI_PASSWORD", "")

    # ── Job Search Keywords & Locations ──────────────────────────
    KEYWORDS: list[str] = _list(
        "NAUKRI_KEYWORDS",
        "machine learning engineer,artificial intelligence engineer,ai engineer,"
        "deep learning,ml engineer,deep learning engineer,python engineer"
    )
    LOCATIONS: list[str] = _list(
        "NAUKRI_LOCATIONS",
        ""  # Empty means Global / All World (no city or country restriction)
    )

    # ── Filters ──────────────────────────────────────────────────
    MAX_TARGET_EXPERIENCE: float = float(os.getenv("NAUKRI_MAX_TARGET_EXPERIENCE", os.getenv("MAX_TARGET_EXPERIENCE", "3.0")))
    # Freshness in days: e.g. 15 (last 15 days). 0 or empty = all-time / no freshness filter
    FRESHNESS_DAYS: int = _int("NAUKRI_FRESHNESS_DAYS", 15)

    TARGET_ROLE_KEYWORDS: list[str] = _list(
        "TARGET_ROLE_KEYWORDS",
        "machine learning,ai,python,ml,data science,deep learning,"
        "nlp,mlops,generative ai,genai,llm,ai engineer,ml engineer,"
        "artificial intelligence,deep learning engineer,python engineer"
    )

    # ── Pipeline Modes ───────────────────────────────────────────
    # true  = Full: scrape Naukri → filter → auto-apply + recruiter email → send
    # false = Backlog mode: skip scraping → apply to saved jobs in MongoDB → AI email
    SCRAPE_MODE: bool = _bool("NAUKRI_SCRAPE_MODE", True)
    AUTO_APPLY : bool = _bool("NAUKRI_AUTO_APPLY", True)
    # Headless MUST be false by default because Naukri Akamai WAF blocks headless with 403 Access Denied
    HEADLESS   : bool = _bool("NAUKRI_HEADLESS", False)

    # ── Limits & Cooldowns ───────────────────────────────────────
    PAGES_PER_SEARCH     : int = _int("NAUKRI_PAGES_PER_SEARCH", 2)
    MAX_POSTS_PER_KEYWORD: int = _int("NAUKRI_MAX_POSTS_PER_KEYWORD", 30)
    MAX_APPLIES_PER_DAY  : int = _int("NAUKRI_MAX_APPLIES_PER_DAY", 40)
    APPLY_COOLDOWN_DAYS  : int = _int("NAUKRI_APPLY_COOLDOWN_DAYS", 30)
    EMAIL_COOLDOWN_DAYS  : int = _int("EMAIL_COOLDOWN_DAYS", 15)
    MAX_EMAILS_PER_DAY   : int = _int("MAX_EMAILS_PER_DAY", 30)
    DELAY_BETWEEN_ACTIONS: int = _int("NAUKRI_DELAY_BETWEEN_ACTIONS", 4)

    # ── Candidate Profile & Screening Responses ──────────────────
    YOUR_NAME             = os.getenv("YOUR_NAME", "Abhishek Kumar")
    YOUR_ROLE             = os.getenv("YOUR_ROLE", "AI/ML Engineer")
    YOUR_SKILLS           = os.getenv("YOUR_SKILLS", "Python, Machine Learning, Deep Learning, NLP, Generative AI, LLMs, PyTorch, TensorFlow")
    YOUR_EXPERIENCE       = os.getenv("YOUR_EXPERIENCE", "2.5 years")
    RELEVANT_EXPERIENCE   = os.getenv("RELEVANT_EXPERIENCE", "2 years")
    YOUR_MOBILE           = os.getenv("YOUR_MOBILE", "+91-9431853882")
    YOUR_ALTERNATE_MOBILE = os.getenv("YOUR_ALTERNATE_MOBILE", "8986136031")
    YOUR_ALTERNATE_EMAIL  = os.getenv("YOUR_ALTERNATE_EMAIL", "abhirajaryan1015@gmail.com")
    YOUR_LINKEDIN         = os.getenv("YOUR_LINKEDIN", "https://www.linkedin.com/in/abhishek-kumar-a26b3522a/")
    YOUR_GITHUB           = os.getenv("YOUR_GITHUB", "https://github.com/abhish12345")
    YOUR_PORTFOLIO        = os.getenv("YOUR_PORTFOLIO", "https://abhi-portfolio-green.vercel.app/")
    RESUME_PATH           = os.getenv("RESUME_PATH", "assets/Abhishek_Kumar.pdf")

    # Compensation & Availability
    CURRENT_CTC           = os.getenv("CURRENT_CTC", "5.19 LPA")
    EXPECTED_CTC          = os.getenv("EXPECTED_CTC", "8.50 LPA")
    NOTICE_PERIOD         = os.getenv("NOTICE_PERIOD", "30 days")
    HIGHEST_QUALIFICATION = os.getenv("HIGHEST_QUALIFICATION", "B.Tech in Electronics & Communication")
    CURRENT_LOCATION      = os.getenv("CURRENT_LOCATION", "Noida, UP")
    OFFERS_IN_HAND        = os.getenv("OFFERS_IN_HAND", "1")

    # ── Ollama ───────────────────────────────────────────────────
    OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    OLLAMA_MODEL    = os.getenv("OLLAMA_MODEL", "gemma3:27b")

    # ── SMTP Email (for recruiter emails found in job descriptions)
    SMTP_HOST     = os.getenv("SMTP_HOST", "smtp.gmail.com")
    SMTP_PORT     = _int("SMTP_PORT", 587)
    SMTP_EMAIL    = os.getenv("SMTP_EMAIL", "")
    SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")

    # ── MongoDB ──────────────────────────────────────────────────
    MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
    MONGO_DB  = os.getenv("MONGO_DB", "linkedin_scraper")
    NAUKRI_JOBS_COLLECTION    = "naukri_scraped_jobs"
    NAUKRI_APPLIED_COLLECTION = "naukri_applied_jobs"
    NAUKRI_EMAILS_COLLECTION  = "naukri_extracted_emails"
    NAUKRI_SENT_COLLECTION    = "naukri_sent_emails"

    @classmethod
    def display(cls):
        mode = "🟢 FULL PIPELINE (Scrape + Apply + Email)" if cls.SCRAPE_MODE else "🟡 BACKLOG MODE (Skip Scrape ➜ Apply to DB Jobs + Email)"
        loc_display = "Global / Worldwide (All Locations)" if (not cls.LOCATIONS or cls.LOCATIONS == [""] or "all" in cls.LOCATIONS) else ", ".join(cls.LOCATIONS)
        fresh_display = f"Last {cls.FRESHNESS_DAYS} days" if cls.FRESHNESS_DAYS > 0 else "All Time (No freshness filter)"

        print("=" * 55)
        print("📋 NAUKRI CONFIGURATION")
        print("=" * 55)
        print(f"  Pipeline Mode    : {mode}")
        print(f"  Keywords         : {', '.join(cls.KEYWORDS)}")
        print(f"  Locations        : {loc_display}")
        print(f"  Freshness Filter : {fresh_display}")
        print(f"  Target Max Exp   : <= {cls.MAX_TARGET_EXPERIENCE} years")
        print(f"  Browser Mode     : {'Visible Chrome (Safe from Akamai WAF)' if not cls.HEADLESS else 'Headless'}")
        print(f"  Auto Apply       : {'✅ Yes' if cls.AUTO_APPLY else '❌ No'}")
        print(f"  Ollama Model     : {cls.OLLAMA_MODEL}")
        print(f"  Your Role        : {cls.YOUR_ROLE}")
        print(f"  Total Exp        : {cls.YOUR_EXPERIENCE} (Relevant: {cls.RELEVANT_EXPERIENCE})")
        print(f"  Current CTC      : {cls.CURRENT_CTC}")
        print(f"  Expected CTC     : {cls.EXPECTED_CTC}")
        print(f"  Notice Period    : {cls.NOTICE_PERIOD}")
        print(f"  Offers in Hand   : {cls.OFFERS_IN_HAND}")
        print(f"  Max Applies/Day  : {cls.MAX_APPLIES_PER_DAY}")
        print(f"  Apply Cooldown   : {cls.APPLY_COOLDOWN_DAYS} days")
        print(f"  Resume           : {cls.RESUME_PATH}")
        print("=" * 55)


if __name__ == "__main__":
    NaukriConfig.display()
