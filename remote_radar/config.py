"""
remote_radar/config.py
Configuration for Direct Startup ATS Auto-Apply (Ashby, Greenhouse, Lever) + HN Hiring Cold Email.
No logins or API keys required for job discovery.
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


class RemoteRadarConfig:
    # ── Direct ATS + HN Sources ──────────────────────────────────
    SOURCES: list[str] = _list("RR_SOURCES", "ashby,greenhouse,lever,hn_hiring")
    ASHBY_SLUGS: list[str] = _list(
        "RR_ASHBY_SLUGS",
        "sarvam,langchain,deepgram,pinecone,weaviate,openai,harvey,cohere,"
        "perplexity,modal,baseten,cursor,replit,linear,supabase,vapi,"
        "cartesia,elevenlabs,livekit",
    )
    GREENHOUSE_SLUGS: list[str] = _list(
        "RR_GREENHOUSE_SLUGS",
        "anthropic,scaleai,togetherai,assemblyai,careem",
    )
    LEVER_SLUGS: list[str] = _list("RR_LEVER_SLUGS", "meesho")

    SCRAPE_MODE: bool = _bool("RR_SCRAPE_MODE", True)
    AUTO_APPLY: bool  = _bool("RR_AUTO_APPLY", True)
    HEADLESS: bool    = _bool("RR_HEADLESS", True)

    # ── Filters ──────────────────────────────────────────────────
    MAX_TARGET_EXPERIENCE: float = float(
        os.getenv("RR_MAX_TARGET_EXPERIENCE", os.getenv("MAX_TARGET_EXPERIENCE", "3.0"))
    )
    FRESHNESS_DAYS: int = _int("RR_FRESHNESS_DAYS", 30)
    TARGET_ROLE_KEYWORDS: list[str] = _list(
        "TARGET_ROLE_KEYWORDS",
        "machine learning,ai,python,ml,data science,deep learning,"
        "nlp,mlops,generative ai,genai,llm,ai engineer,ml engineer,"
        "computer vision,opencv,image processing,rag,fastapi,pytorch",
    )

    # ── Safety Quotas ────────────────────────────────────────────
    MAX_APPLIES_PER_DAY: int   = _int("RR_MAX_APPLIES_PER_DAY", 30)
    APPLY_COOLDOWN_DAYS: int   = _int("RR_APPLY_COOLDOWN_DAYS", 30)
    DELAY_BETWEEN_ACTIONS: int = _int("RR_DELAY_BETWEEN_ACTIONS", 3)

    # ── Candidate Profile ────────────────────────────────────────
    YOUR_NAME             = os.getenv("YOUR_NAME", "Abhishek Kumar")
    YOUR_ROLE             = os.getenv("YOUR_ROLE", "AI/ML Engineer")
    YOUR_SKILLS           = os.getenv("YOUR_SKILLS", "Python, Machine Learning, Deep Learning, Computer Vision, LLMs, RAG, PyTorch, FastAPI")
    YOUR_EXPERIENCE       = os.getenv("YOUR_EXPERIENCE", "2.5+ years")
    RELEVANT_EXPERIENCE   = os.getenv("RELEVANT_EXPERIENCE", "2 years")
    YOUR_MOBILE           = os.getenv("YOUR_MOBILE", "9431853882")
    YOUR_LINKEDIN         = os.getenv("YOUR_LINKEDIN", "")
    YOUR_GITHUB           = os.getenv("YOUR_GITHUB", "")
    YOUR_PORTFOLIO        = os.getenv("YOUR_PORTFOLIO", "")
    CURRENT_LOCATION      = os.getenv("CURRENT_LOCATION", "Uttar Pradesh, India")
    CURRENT_CTC           = os.getenv("CURRENT_CTC", "5.19 LPA")
    EXPECTED_CTC          = os.getenv("EXPECTED_CTC", "8.50 LPA")
    NOTICE_PERIOD         = os.getenv("NOTICE_PERIOD", "30 days")
    RESUME_PATH           = os.getenv("RESUME_PATH", "assets/Abhishek_Kumar.pdf")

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
    RR_JOBS_COLLECTION    = "rr_scraped_jobs"
    RR_APPLIED_COLLECTION = "rr_applied_jobs"
    RR_EMAILS_COLLECTION  = "rr_extracted_emails"
    RR_SENT_COLLECTION    = "rr_sent_emails"

    @classmethod
    def display(cls):
        print("=" * 60)
        print("🚀 STARTUP ATS RADAR & AUTO-APPLIER (Ashby/Greenhouse/Lever)")
        print("=" * 60)
        print(f"  Sources          : {', '.join(cls.SOURCES)}")
        print(f"  Startup Boards   : {len(cls.ASHBY_SLUGS)} Ashby | {len(cls.GREENHOUSE_SLUGS)} Greenhouse | {len(cls.LEVER_SLUGS)} Lever")
        print(f"  Mode             : {'🟢 Live Fetch + Auto-Apply + Email' if cls.SCRAPE_MODE else '🟡 MongoDB Backlog'}")
        print(f"  Auto Apply       : {'✅ Yes' if cls.AUTO_APPLY else '❌ No'} (Max {cls.MAX_APPLIES_PER_DAY}/24h | Headless={cls.HEADLESS})")
        print(f"  Eligibility      : 🌍 Worldwide Remote | 🇮🇳 All India (Relocate) | 🛂 Visa Sponsor")
        print(f"  Max Target Exp   : <= {cls.MAX_TARGET_EXPERIENCE:.1f} years | Freshness: <= {cls.FRESHNESS_DAYS}d")
        print(f"  Ollama Model     : {cls.OLLAMA_MODEL}")
        print(f"  Resume           : {cls.RESUME_PATH}")
        print("=" * 60)
