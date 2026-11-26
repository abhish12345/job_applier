"""
remote_radar/config.py
Configuration for the Global Remote, Contract & Freelance Radar pipeline.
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


class RemoteRadarConfig:
    # ── Sources ──────────────────────────────────────────────────
    SOURCES: list[str] = _list(
        "RR_SOURCES",
        "himalayas,remotive,jobicy,remoteok,hn_hiring,weworkremotely,workingnomads,arbeitnow",
    )
    SCRAPE_MODE: bool = _bool("RR_SCRAPE_MODE", True)
    CONTRACT_FIRST: bool = _bool("RR_CONTRACT_FIRST", True)

    # ── Filters ──────────────────────────────────────────────────
    MAX_TARGET_EXPERIENCE: float = float(
        os.getenv("RR_MAX_TARGET_EXPERIENCE", os.getenv("MAX_TARGET_EXPERIENCE", "3.0"))
    )
    TARGET_ROLE_KEYWORDS: list[str] = _list(
        "TARGET_ROLE_KEYWORDS",
        "machine learning,ai,python,ml,data science,deep learning,"
        "nlp,mlops,generative ai,genai,llm,ai engineer,ml engineer,"
        "computer vision,opencv,image processing,rag,fastapi,pytorch",
    )

    # ── Candidate Profile ────────────────────────────────────────
    YOUR_NAME        = os.getenv("YOUR_NAME", "Abhishek Kumar")
    YOUR_ROLE        = os.getenv("YOUR_ROLE", "AI/ML Engineer")
    YOUR_SKILLS      = os.getenv("YOUR_SKILLS", "Python, Machine Learning, Deep Learning, Computer Vision, LLMs, RAG, PyTorch, FastAPI")
    YOUR_EXPERIENCE  = os.getenv("YOUR_EXPERIENCE", "2.5+ years")
    RESUME_PATH      = os.getenv("RESUME_PATH", "assets/Abhishek_Kumar.pdf")

    # ── Ollama & Email ───────────────────────────────────────────
    OLLAMA_BASE_URL     = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    OLLAMA_MODEL        = os.getenv("OLLAMA_MODEL", "qwen2.5:14b")
    SMTP_EMAIL          = os.getenv("SMTP_EMAIL", "")
    SMTP_PASSWORD       = os.getenv("SMTP_PASSWORD", "")
    EMAIL_COOLDOWN_DAYS = _int("EMAIL_COOLDOWN_DAYS", 15)
    MAX_EMAILS_PER_DAY  = _int("MAX_EMAILS_PER_DAY", 40)

    # ── MongoDB ──────────────────────────────────────────────────
    MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
    MONGO_DB  = os.getenv("MONGO_DB", "linkedin_scraper")
    RR_JOBS_COLLECTION   = "rr_scraped_jobs"
    RR_EMAILS_COLLECTION = "rr_extracted_emails"
    RR_SENT_COLLECTION   = "rr_sent_emails"

    @classmethod
    def display(cls):
        print("=" * 55)
        print("🌍 REMOTE RADAR CONFIGURATION (Global Remote/Contract)")
        print("=" * 55)
        print(f"  Sources          : {', '.join(cls.SOURCES)}")
        print(f"  Mode             : {'🟢 Live API Fetch' if cls.SCRAPE_MODE else '🟡 MongoDB Backlog'}")
        print(f"  Max Target Exp   : <= {cls.MAX_TARGET_EXPERIENCE:.1f} years")
        print(f"  Contract Priority: {'✅ Yes' if cls.CONTRACT_FIRST else 'No'}")
        print(f"  Ollama Model     : {cls.OLLAMA_MODEL}")
        print(f"  SMTP Email       : {cls.SMTP_EMAIL}")
        print(f"  Resume           : {cls.RESUME_PATH}")
        print("=" * 55)
