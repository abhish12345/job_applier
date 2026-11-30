"""
remote_radar/database/mongo_handler.py
MongoDB persistence for Direct Startup ATS Radar (jobs, applications, emails, sent).
"""

from datetime import datetime, timedelta, timezone
from pymongo import MongoClient, ASCENDING
from pymongo.errors import DuplicateKeyError


class RemoteRadarMongoHandler:
    def __init__(
        self,
        uri: str,
        db_name: str,
        jobs_col: str,
        emails_col: str,
        sent_col: str,
        applied_col: str = "rr_applied_jobs",
    ):
        self.client = MongoClient(uri, serverSelectionTimeoutMS=5000)
        self.db = self.client[db_name]
        self.jobs = self.db[jobs_col]
        self.applied = self.db[applied_col]
        self.emails = self.db[emails_col]
        self.sent = self.db[sent_col]
        self._ensure_indexes()
        print(f"[RR MongoDB] ✅ Connected to '{db_name}'")

    def _ensure_indexes(self):
        self.jobs.create_index([("job_id", ASCENDING)], unique=True, sparse=True)
        self.applied.create_index([("job_id", ASCENDING)], unique=True, sparse=True)
        self.emails.create_index([("email", ASCENDING)], unique=True, sparse=True)
        self.sent.create_index([("email", ASCENDING), ("sent_at", ASCENDING)])

    def save_job(self, job: dict) -> bool:
        """Save fetched job or refresh metadata on duplicate. Returns True if new."""
        now = datetime.now(timezone.utc)
        try:
            self.jobs.insert_one({**job, "scraped_at": now, "last_seen_at": now})
            return True
        except DuplicateKeyError:
            jid = job.get("job_id")
            if jid:
                try:
                    self.jobs.update_one(
                        {"job_id": jid},
                        {"$set": {
                            "title":        job.get("title", ""),
                            "company":      job.get("company", ""),
                            "ats_type":     job.get("ats_type", ""),
                            "job_type":     job.get("job_type", ""),
                            "location":     job.get("location", ""),
                            "description":  job.get("description", ""),
                            "apply_url":    job.get("apply_url", ""),
                            "emails":       job.get("emails", []),
                            "eligible":     job.get("eligible", True),
                            "eligibility_reason": job.get("eligibility_reason", ""),
                            "posted_at":    job.get("posted_at", ""),
                            "last_seen_at": now,
                        }},
                    )
                except Exception:
                    pass
            return False
        except Exception as e:
            print(f"[RR MongoDB] save_job error: {e}")
            return False

    def clean_irrelevant_jobs(self, job_ids: list[str]) -> int:
        """Remove unapplied rejected/ineligible jobs from rr_scraped_jobs."""
        if not job_ids:
            return 0
        try:
            unique_ids = list({jid for jid in job_ids if jid})
            if not unique_ids:
                return 0
            protected_ids = set(self.applied.distinct("job_id", {"job_id": {"$in": unique_ids}}))
            to_delete = [jid for jid in unique_ids if jid not in protected_ids]
            if not to_delete:
                return 0
            res = self.jobs.delete_many({"job_id": {"$in": to_delete}})
            return res.deleted_count
        except Exception as e:
            print(f"[RR MongoDB] ⚠️ Error cleaning irrelevant jobs: {e}")
            return 0

    def get_jobs_not_applied(self, cooldown_days: int = 30) -> list[dict]:
        """Return unapplied ATS jobs sorted newest posted_at / scraped_at first."""
        cutoff = datetime.now(timezone.utc) - timedelta(days=cooldown_days)
        applied_ids = set(
            d["job_id"] for d in self.applied.find(
                {
                    "status": {"$in": ["applied", "already_applied", "ineligible", "closed"]},
                    "applied_at": {"$gte": cutoff},
                },
                {"job_id": 1},
            )
        )
        query = {}
        if applied_ids:
            query["job_id"] = {"$nin": list(applied_ids)}
        jobs = list(self.jobs.find(query))
        jobs.sort(key=lambda d: (str(d.get("posted_at") or ""), str(d.get("scraped_at") or "")), reverse=True)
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
            print(f"[RR MongoDB] save_application error: {e}")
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
        except Exception as e:
            print(f"[RR MongoDB] save_email error: {e}")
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

    def log_sent_email(self, email: str, subject: str, company: str = "", source: str = "remote_radar"):
        try:
            self.sent.insert_one({
                "email": email,
                "company": company,
                "subject": subject,
                "source": source,
                "sent_at": datetime.now(timezone.utc),
            })
            self.emails.update_one(
                {"email": email},
                {"$set": {"status": "sent", "last_sent_at": datetime.now(timezone.utc)}},
            )
        except Exception as e:
            print(f"[RR MongoDB] log_sent_email error: {e}")

    def close(self):
        self.client.close()
