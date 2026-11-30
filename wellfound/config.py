"""
wellfound/config.py
Configuration for the Wellfound Job Application Automator.
Reads from the shared .env at the project root.
"""

import os
import re
from pathlib import Path
from dotenv import load_dotenv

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

def _parse_exp_range(default_min: float = 0.0, default_max: float = 3.0) -> tuple[float, float]:
    """
    Parse min and max target experience from .env.
    Supports WF_EXPERIENCE_RANGE (e.g. '0-3', '0 to 3', '0,3', '3'),
    or individual WF_MIN_EXPERIENCE and WF_MAX_EXPERIENCE,
    falling back to MAX_TARGET_EXPERIENCE.
    """
    raw_range = os.getenv("WF_EXPERIENCE_RANGE", "").strip()
    if raw_range:
        # Matches e.g. "0-3", "0 to 3", "0,3", "1 - 3.5"
        m = re.match(r'^(\d+(?:\.\d+)?)\s*(?:-|–|to|,)\s*(\d+(?:\.\d+)?)$', raw_range, re.IGNORECASE)
        if m:
            return float(m.group(1)), float(m.group(2))
        # Single number e.g. "3" -> 0 to 3
        m = re.match(r'^(\d+(?:\.\d+)?)$', raw_range)
        if m:
            return 0.0, float(m.group(1))

    # Fallback to individual env vars
    min_exp = default_min
    max_exp = default_max

    min_env = os.getenv("WF_MIN_EXPERIENCE")
    if min_env is not None and min_env.strip():
        try:
            min_exp = float(min_env.strip())
        except ValueError:
            pass

    max_env = os.getenv("WF_MAX_EXPERIENCE", os.getenv("MAX_TARGET_EXPERIENCE"))
    if max_env is not None and max_env.strip():
        try:
            max_exp = float(max_env.strip())
        except ValueError:
            pass

    return min_exp, max_exp


class WellfoundConfig:
    # ── Wellfound Credentials ────────────────────────────────────
    EMAIL    = os.getenv("WELLFOUND_EMAIL", "")
    PASSWORD = os.getenv("WELLFOUND_PASSWORD", "")

    # ── Job Search Settings ──────────────────────────────────────
    # Role slugs from wellfound.com/role/<slug>
    ROLE_SLUGS: list[str] = _list(
        "WELLFOUND_ROLE_SLUGS",
        "machine-learning-engineer,ai-engineer,artificial-intelligence-engineer,"
        "deep-learning,computer-vision,natural-language-processing,"
        "data-scientist,data-engineer,analytics-engineer,"
        "python-developer,backend-engineer,software-engineer"
    )
    # Location slugs e.g. "india,bangalore,noida,remote"
    LOCATION_SLUG: str = os.getenv("WELLFOUND_LOCATION", "india,bangalore,noida,remote")

    # ── Filters ──────────────────────────────────────────────────
    MIN_TARGET_EXPERIENCE, MAX_TARGET_EXPERIENCE = _parse_exp_range(0.0, 3.0)
    TARGET_ROLE_KEYWORDS: list[str] = _list(
        "TARGET_ROLE_KEYWORDS",
        "machine learning,ai,python,ml,data science,deep learning,"
        "nlp,mlops,generative ai,genai,llm,ai engineer,ml engineer"
    )

    # ── Pipeline Mode ────────────────────────────────────────────
    # true  = Full: scrape → filter → auto-apply + email → send
    # false = Backlog mode: skip scraping → apply to saved jobs in MongoDB → AI email
    SCRAPE_MODE: bool = _bool("WF_SCRAPE_MODE", True)

    # ── Auto-Apply Settings ──────────────────────────────────────
    # Whether to click the Apply button on Wellfound natively
    AUTO_APPLY: bool = _bool("WF_AUTO_APPLY", True)
    # Short intro note sent with native Wellfound applications
    APPLY_NOTE_MAX_WORDS: int = _int("WF_APPLY_NOTE_MAX_WORDS", 80)

    # ── Email (for jobs that expose recruiter email in description) ──
    SMTP_HOST    = os.getenv("SMTP_HOST", "smtp.gmail.com")
    SMTP_PORT    = _int("SMTP_PORT", 587)
    SMTP_EMAIL   = os.getenv("SMTP_EMAIL", "")
    SMTP_PASSWORD= os.getenv("SMTP_PASSWORD", "")

    YOUR_NAME      = os.getenv("YOUR_NAME", "Candidate")
    YOUR_ROLE      = os.getenv("YOUR_ROLE", "AI/ML Engineer")
    YOUR_SKILLS    = os.getenv("YOUR_SKILLS", "Python, ML, Deep Learning")
    YOUR_EXPERIENCE= os.getenv("YOUR_EXPERIENCE", "2.5+ years")
    YOUR_MOBILE    = os.getenv("YOUR_MOBILE", "+91-9431853882")
    YOUR_ALTERNATE_MOBILE = os.getenv("YOUR_ALTERNATE_MOBILE", "8986136031")
    YOUR_ALTERNATE_EMAIL  = os.getenv("YOUR_ALTERNATE_EMAIL", "abhirajaryan1015@gmail.com")
    YOUR_LINKEDIN  = os.getenv("YOUR_LINKEDIN", "https://www.linkedin.com/in/abhishek-kumar-a26b3522a/")
    YOUR_GITHUB    = os.getenv("YOUR_GITHUB", "https://github.com/abhish12345")
    YOUR_PORTFOLIO = os.getenv("YOUR_PORTFOLIO", "https://abhi-portfolio-green.vercel.app/")
    RESUME_PATH    = os.getenv("RESUME_PATH", "assets/Abhishek_Kumar.pdf")

    # ── Screening & Compensation ─────────────────────────────────
    CURRENT_CTC           = os.getenv("CURRENT_CTC", "5.19 LPA")
    EXPECTED_CTC          = os.getenv("EXPECTED_CTC", "8.50 LPA")
    NOTICE_PERIOD         = os.getenv("NOTICE_PERIOD", "30 days")
    HIGHEST_QUALIFICATION = os.getenv("HIGHEST_QUALIFICATION", "B.Tech in Electronics & Communication")
    CURRENT_LOCATION      = os.getenv("CURRENT_LOCATION", "Uttar Pradesh, India")
    OFFERS_IN_HAND        = os.getenv("OFFERS_IN_HAND", "1")
    RELEVANT_EXPERIENCE   = os.getenv("RELEVANT_EXPERIENCE", "2 years")

    # ── Ollama ───────────────────────────────────────────────────
    OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    OLLAMA_MODEL    = os.getenv("OLLAMA_MODEL", "gemma3:12b")

    # ── MongoDB ──────────────────────────────────────────────────
    MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
    MONGO_DB  = os.getenv("MONGO_DB", "linkedin_scraper")  # shared DB
    # Wellfound uses separate collections
    WF_JOBS_COLLECTION    = "wf_scraped_jobs"
    WF_APPLIED_COLLECTION = "wf_applied_jobs"
    WF_EMAILS_COLLECTION  = "wf_extracted_emails"
    WF_SENT_COLLECTION    = "wf_sent_emails"

    # ── Safety Limits ────────────────────────────────────────────
    FRESHNESS_DAYS: int      = _int("WF_FRESHNESS_DAYS", 30)       # 0 = all time
    MAX_APPLIES_PER_DAY: int = _int("WF_MAX_APPLIES_PER_DAY", 40)
    APPLY_COOLDOWN_DAYS: int = _int("WF_APPLY_COOLDOWN_DAYS", 30)
    EMAIL_COOLDOWN_DAYS: int = _int("EMAIL_COOLDOWN_DAYS", 15)
    MAX_EMAILS_PER_DAY : int = _int("MAX_EMAILS_PER_DAY", 30)
    DELAY_BETWEEN_ACTIONS: int = _int("WF_DELAY_BETWEEN_ACTIONS", 4)  # seconds

    # ── Browser ──────────────────────────────────────────────────
    HEADLESS: bool = _bool("WF_HEADLESS", _bool("HEADLESS", True))

    @classmethod
    def display(cls):
        mode = "🟢 FULL PIPELINE (Scrape + Apply + Email)" if cls.SCRAPE_MODE else "🟡 BACKLOG MODE (Skip Scrape ➜ Apply to DB Jobs + Email)"
        print("=" * 55)
        print("📋 WELLFOUND CONFIGURATION")
        print("=" * 55)
        print(f"  Pipeline Mode    : {mode}")
        print(f"  Headless         : {'✅ Yes (Background)' if cls.HEADLESS else '🖥️  No (Visible Browser)'}")
        print(f"  Role Slugs       : {cls.ROLE_SLUGS[:3]}...")
        print(f"  Location         : {cls.LOCATION_SLUG}")
        print(f"  Auto Apply       : {'✅ Yes' if cls.AUTO_APPLY else '❌ No'}")
        print(f"  Ollama Model     : {cls.OLLAMA_MODEL}")
        print(f"  SMTP Email       : {cls.SMTP_EMAIL}")
        print(f"  MongoDB URI      : {cls.MONGO_URI}")
        print(f"  Your Role        : {cls.YOUR_ROLE}")
        print(f"  Target Experience: {cls.MIN_TARGET_EXPERIENCE:.0f} - {cls.MAX_TARGET_EXPERIENCE:.0f} years")
        print(f"  Freshness Filter : {'Last ' + str(cls.FRESHNESS_DAYS) + ' days' if cls.FRESHNESS_DAYS > 0 else 'All time'}")
        print(f"  Max Applies/Day  : {cls.MAX_APPLIES_PER_DAY}")
        print(f"  Apply Cooldown   : {cls.APPLY_COOLDOWN_DAYS} days")
        print(f"  Resume           : {cls.RESUME_PATH}")
        print("=" * 55)

    @classmethod
    def validate(cls):
        errors = []
        if cls.SCRAPE_MODE:
            if not cls.EMAIL:
                errors.append("WELLFOUND_EMAIL is required")
            if not cls.PASSWORD:
                errors.append("WELLFOUND_PASSWORD is required")
        if not cls.SMTP_EMAIL:
            errors.append("SMTP_EMAIL is required")
        if not cls.SMTP_PASSWORD:
            errors.append("SMTP_PASSWORD is required")
        if errors:
            print("\n[Config] ❌ Missing required settings:")
            for e in errors:
                print(f"   • {e}")
            return False
        return True
