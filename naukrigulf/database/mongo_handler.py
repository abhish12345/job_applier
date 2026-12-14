"""
naukrigulf/database/mongo_handler.py
MongoDB persistence for Naukrigulf (UAE / Dubai) jobs, applications, and emails.
"""

import re
from datetime import datetime, timedelta, timezone
from pymongo import MongoClient, ASCENDING
from pymongo.errors import DuplicateKeyError


class NaukriGulfMongoHandler:
    def __init__(
        self,
        uri: str,
        db_name: str,
        jobs_col: str,
        applied_col: str,
        emails_col: str,
        sent_col: str,
    ):
        self.client = MongoClient(uri, serverSelectionTimeoutMS=5000)
        self.db = self.client[db_name]
        self.jobs = self.db[jobs_col]
        self.applied = self.db[applied_col]
        self.emails = self.db[emails_col]
        self.sent = self.db[sent_col]
        self._ensure_indexes()
        print(f"[NaukriGulf MongoDB] ✅ Connected to '{db_name}'")

    def _ensure_indexes(self):
        self.jobs.create_index([("job_id", ASCENDING)], unique=True, sparse=True)
        self.applied.create_index([("job_id", ASCENDING)], unique=True, sparse=True)
        self.emails.create_index([("email", ASCENDING)], unique=True, sparse=True)
        self.sent.create_index([("email", ASCENDING), ("sent_at", ASCENDING)])

    def save_job(self, job: dict) -> bool:
        try:
            doc = {**job, "scraped_at": datetime.now(timezone.utc)}
            self.jobs.insert_one(doc)
            return True
        except DuplicateKeyError:
            return False
        except Exception as e:
            print(f"[NaukriGulf MongoDB] save_job error: {e}")
            return False

    def clean_irrelevant_jobs(self, job_ids: list[str]) -> int:
        if not job_ids:
            return 0
        try:
            unique_ids = list({jid for jid in job_ids if jid})
            if not unique_ids:
                return 0
            protected = set(self.applied.distinct("job_id", {"job_id": {"$in": unique_ids}}))
            to_delete = [jid for jid in unique_ids if jid not in protected]
            if not to_delete:
                return 0
            return self.jobs.delete_many({"job_id": {"$in": to_delete}}).deleted_count
        except Exception as e:
            print(f"[NaukriGulf MongoDB] ⚠️ clean error: {e}")
            return 0

    @staticmethod
    def _parse_posted_ts(posted_date: str | None, scraped_at: datetime) -> float:
        if not posted_date:
            return (scraped_at - timedelta(days=7)).timestamp()
        t = str(posted_date).strip().lower()
        if any(k in t for k in ("just now", "today", "hour")):
            return scraped_at.timestamp()
        m = re.search(r"(\d+)\s*day", t)
        if m:
            return (scraped_at - timedelta(days=int(m.group(1)))).timestamp()
        # e.g. "Posted on 12 Nov" or "12 Nov"
        m_dt = re.search(r"(\d{1,2})\s+([a-z]{3})", t)
        if m_dt:
            try:
                parsed = datetime.strptime(f"{m_dt.group(1)} {m_dt.group(2)} {scraped_at.year}", "%d %b %Y").replace(tzinfo=timezone.utc)
                if parsed > scraped_at + timedelta(days=2):
                    parsed = parsed.replace(year=scraped_at.year - 1)
                return parsed.timestamp()
            except Exception:
                pass
        return (scraped_at - timedelta(days=7)).timestamp()

    def get_jobs_not_applied(self, cooldown_days: int = 30) -> list[dict]:
        cutoff = datetime.now(timezone.utc) - timedelta(days=cooldown_days)
        fail_cutoff = datetime.now(timezone.utc) - timedelta(days=3)
        applied_ids = set(
            d["job_id"] for d in self.applied.find(
                {
                    "$or": [
                        {
                            "status": {"$in": ["applied", "already_applied", "external_ats", "closed", "ineligible"]},
                            "applied_at": {"$gte": cutoff},
                        },
                        {
                            "status": "failed",
                            "applied_at": {"$gte": fail_cutoff},
                        },
                    ]
                },
                {"job_id": 1},
            )
        )
        query = {"job_id": {"$nin": list(applied_ids)}} if applied_ids else {}
        jobs = list(self.jobs.find(query))
        jobs.sort(
            key=lambda d: self._parse_posted_ts(
                d.get("posted_date"),
                d.get("scraped_at").replace(tzinfo=timezone.utc)
                if isinstance(d.get("scraped_at"), datetime) and d.get("scraped_at").tzinfo is None
                else (d.get("scraped_at") if isinstance(d.get("scraped_at"), datetime) else datetime(1970, 1, 1, tzinfo=timezone.utc)),
            ),
            reverse=True,
        )
        return jobs

    def save_application(self, result: dict) -> bool:
        try:
            doc = {**result, "applied_at": datetime.now(timezone.utc)}
            job_id = result.get("job_id")
            if job_id:
                self.applied.update_one({"job_id": job_id}, {"$set": doc}, upsert=True)
            else:
                self.applied.insert_one(doc)
            return True
        except Exception as e:
            print(f"[NaukriGulf MongoDB] save_application error: {e}")
            return False

    def get_applies_last_24h(self) -> int:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
        try:
            return self.applied.count_documents({"status": "applied", "applied_at": {"$gte": cutoff}})
        except Exception:
            return 0

    def save_email(self, record: dict) -> bool:
        try:
            self.emails.insert_one({**record, "extracted_at": datetime.now(timezone.utc), "status": "pending"})
            return True
        except DuplicateKeyError:
            return False
        except Exception:
            return False

    def mark_email_invalid(self, email: str, reason: str = "invalid"):
        try:
            self.emails.update_one(
                {"email": email.lower().strip()},
                {"$set": {"status": "invalid", "invalid_reason": reason, "updated_at": datetime.now(timezone.utc)}},
            )
        except Exception:
            pass

    def get_pending_emails(self, cooldown_days: int = 15) -> list[dict]:
        cutoff = datetime.now(timezone.utc) - timedelta(days=cooldown_days)
        recently_sent = set(d["email"] for d in self.sent.find({"sent_at": {"$gte": cutoff}}, {"email": 1}))
        query = {"status": {"$nin": ["invalid", "invalid_mx", "bounced"]}}
        if recently_sent:
            query["email"] = {"$nin": list(recently_sent)}
        return list(self.emails.find(query).sort("extracted_at", -1))

    def log_sent_email(self, email: str, subject: str, company: str = ""):
        try:
            self.sent.insert_one({
                "email": email,
                "company": company,
                "subject": subject,
                "sent_at": datetime.now(timezone.utc),
            })
            self.emails.update_one(
                {"email": email},
                {"$set": {"status": "sent", "last_sent_at": datetime.now(timezone.utc)}},
            )
        except Exception:
            pass

    def close(self):
        self.client.close()
