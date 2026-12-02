"""
utils/qa_logger.py
Shared JSON logger for all screening Q&A solved across Naukri and Wellfound.
Writes to logs/screening_qa_log.json for auditing, testing, and accuracy checks.
"""

import json
import threading
from datetime import datetime, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
QA_LOG_FILE = ROOT_DIR / "logs" / "screening_qa_log.json"
_LOCK = threading.Lock()


def _read_entries() -> list[dict]:
    if not QA_LOG_FILE.exists():
        return []
    try:
        data = json.loads(QA_LOG_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _write_entries(entries: list[dict]) -> None:
    QA_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = QA_LOG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(entries, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(QA_LOG_FILE)


def log_qa_entry(
    platform: str,
    job: dict,
    question: str,
    answer: str,
    field_type: str = "text",
    solver: str = "ai",
    apply_status: str = "pending",
) -> None:
    """Append a single screening Q&A record to logs/screening_qa_log.json."""
    if not question and not answer:
        return
    entry = {
        "timestamp":    datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "platform":     platform,
        "job_id":       str(job.get("job_id") or ""),
        "company":      str(job.get("company") or ""),
        "job_title":    str(job.get("title") or ""),
        "question":     str(question).strip()[:500],
        "answer":       str(answer).strip()[:500],
        "field_type":   field_type,
        "solver":       solver,
        "apply_status": apply_status,
    }
    with _LOCK:
        entries = _read_entries()
        entries.append(entry)
        _write_entries(entries)


def update_job_qa_status(platform: str, job_id: str, apply_status: str) -> None:
    """Tag all pending Q&A entries for a job with its final application outcome."""
    jid = str(job_id or "")
    if not jid or not apply_status:
        return
    with _LOCK:
        entries = _read_entries()
        changed = False
        for e in reversed(entries):
            if e.get("platform") == platform and e.get("job_id") == jid and e.get("apply_status") == "pending":
                e["apply_status"] = apply_status
                changed = True
        if changed:
            _write_entries(entries)
