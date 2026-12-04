"""
naukrigulf/config.py
Configuration for the Naukrigulf.com (UAE / Dubai / GCC) Job Automation Pipeline.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
ENV_PATH = ROOT_DIR / ".env"
if ENV_PATH.exists():
    load_dotenv(dotenv_path=ENV_PATH, override=True)
else:
    load_dotenv(override=True)


def _bool(key: str, default: bool = True) -> bool:
    return os.getenv(key, str(default)).strip().lower() in ("1", "true", "yes", "on")


def _int(key: str, default: int = 0) -> int:
    try:
        return int(os.getenv(key, str(default)).strip())
    except ValueError:
        return default


def _list(key: str, default: str = "") -> list[str]:
    raw = os.getenv(key, default)
    return [x.strip() for x in raw.split(",") if x.strip()]


class NaukriGulfConfig:
    # ── Search & Filters ─────────────────────────────────────────
    KEYWORDS: list[str] = _list(
        "NG_KEYWORDS",
        "artificial intelligence,machine learning,ai engineer,ml engineer,"
        "generative ai,llm,data scientist,deep learning,python developer,computer vision",
    )
    LOCATIONS: list[str] = _list("NG_LOCATIONS", "uae,dubai")
    TARGET_ROLE_KEYWORDS: list[str] = _list(
        "TARGET_ROLE_KEYWORDS",
        "machine learning,ai,python,ml,data science,deep learning,nlp,mlops,"
        "generative ai,genai,llm,ai engineer,ml engineer,computer vision,opencv,"
        "rag,langchain,fastapi,pytorch,data scientist,python developer",
    )
    MAX_TARGET_EXPERIENCE: float = float(
        os.getenv("NG_MAX_TARGET_EXPERIENCE", os.getenv("MAX_TARGET_EXPERIENCE", "3.0"))
    )
    FRESHNESS_DAYS: int = _int("NG_FRESHNESS_DAYS", 30)

    # ── Pipeline & Safety ────────────────────────────────────────
    SCRAPE_MODE: bool           = _bool("NG_SCRAPE_MODE", True)
    AUTO_APPLY: bool            = _bool("NG_AUTO_APPLY", True)
    HEADLESS: bool              = _bool("NG_HEADLESS", False)
    MAX_APPLIES_PER_DAY: int    = _int("NG_MAX_APPLIES_PER_DAY", 50)
    APPLY_COOLDOWN_DAYS: int    = _int("NG_APPLY_COOLDOWN_DAYS", 30)
    EMAIL_COOLDOWN_DAYS: int    = _int("EMAIL_COOLDOWN_DAYS", 15)
    MAX_EMAILS_PER_DAY: int     = _int("MAX_EMAILS_PER_DAY", 40)
    DELAY_BETWEEN_ACTIONS: int  = _int("NG_DELAY_BETWEEN_ACTIONS", 4)
    PAGES_PER_SEARCH: int       = _int("NG_PAGES_PER_SEARCH", 2)

    # ── Candidate Profile ────────────────────────────────────────
    YOUR_NAME             = os.getenv("YOUR_NAME", "Abhishek Kumar")
    YOUR_ROLE             = os.getenv("YOUR_ROLE", "AI/ML Engineer")
    YOUR_SKILLS           = os.getenv("YOUR_SKILLS", "Python, Machine Learning, Deep Learning, Computer Vision, LLMs, RAG, PyTorch, FastAPI")
    YOUR_EXPERIENCE       = os.getenv("YOUR_EXPERIENCE", "2.5+ years")
    RELEVANT_EXPERIENCE   = os.getenv("RELEVANT_EXPERIENCE", "2 years")
    YOUR_MOBILE           = os.getenv("YOUR_MOBILE", "+91-9431853882")
    CURRENT_CTC           = os.getenv("CURRENT_CTC", "5.19 LPA")
    EXPECTED_CTC          = os.getenv("EXPECTED_CTC", "8.50 LPA")
    NOTICE_PERIOD         = os.getenv("NOTICE_PERIOD", "30 days")
    HIGHEST_QUALIFICATION = os.getenv("HIGHEST_QUALIFICATION", "B.Tech in Electronics & Communication")
    CURRENT_LOCATION      = os.getenv("CURRENT_LOCATION", "Uttar Pradesh, India")
    OFFERS_IN_HAND        = os.getenv("OFFERS_IN_HAND", "1")
    RESUME_PATH           = os.getenv("RESUME_PATH", "assets/Abhishek_Kumar.pdf")

    # ── Ollama & Email ───────────────────────────────────────────
    OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    OLLAMA_MODEL    = os.getenv("OLLAMA_MODEL", "qwen2.5:14b")
    SMTP_EMAIL      = os.getenv("SMTP_EMAIL", "")
    SMTP_PASSWORD   = os.getenv("SMTP_PASSWORD", "")

    # ── MongoDB ──────────────────────────────────────────────────
    MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
    MONGO_DB  = os.getenv("MONGO_DB", "linkedin_scraper")
    NG_JOBS_COLLECTION    = "ng_scraped_jobs"
    NG_APPLIED_COLLECTION = "ng_applied_jobs"
    NG_EMAILS_COLLECTION  = "ng_extracted_emails"
    NG_SENT_COLLECTION    = "ng_sent_emails"

    @classmethod
    def display(cls):
        print("=" * 55)
        print("🌴 NAUKRIGULF (UAE / DUBAI) CONFIGURATION")
        print("=" * 55)
        mode = "🟢 FULL PIPELINE (Scrape + Apply + Email)" if cls.SCRAPE_MODE else "🟡 BACKLOG MODE"
        print(f"  Pipeline Mode    : {mode}")
        print(f"  Keywords         : {', '.join(cls.KEYWORDS[:5])}...")
        print(f"  Locations        : {', '.join(cls.LOCATIONS)}")
        print(f"  Target Max Exp   : <= {cls.MAX_TARGET_EXPERIENCE:.1f} years")
        print(f"  Freshness Filter : Last {cls.FRESHNESS_DAYS} days")
        print(f"  Auto Apply       : {'✅ Yes' if cls.AUTO_APPLY else '❌ No'} (Max {cls.MAX_APPLIES_PER_DAY}/24h)")
        print(f"  Ollama Model     : {cls.OLLAMA_MODEL}")
        print(f"  Resume           : {cls.RESUME_PATH}")
        print("=" * 55)
