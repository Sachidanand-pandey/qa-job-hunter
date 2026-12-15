"""SQLite persistence, deduplication, and run history tracking."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any

from qa_job_hunter.contact_extractor import is_company_apply_url
from qa_job_hunter.filters import is_fresh_job, matches_cities
from qa_job_hunter.models import (
    JobCategory,
    JobListing,
    _normalize_token,
    is_generic_company,
    normalize_city_token,
    normalize_exp_token,
    normalize_role_core,
)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS jobs (
    dedup_key TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    external_id TEXT NOT NULL,
    title TEXT NOT NULL,
    company TEXT NOT NULL,
    location TEXT NOT NULL,
    country TEXT NOT NULL,
    category TEXT NOT NULL,
    work_mode TEXT NOT NULL,
    employment_type TEXT NOT NULL DEFAULT 'Full-Time',
    is_freelance INTEGER NOT NULL DEFAULT 0,
    visa_sponsored INTEGER NOT NULL DEFAULT 0,
    experience_text TEXT NOT NULL DEFAULT '',
    min_exp_years REAL,
    max_exp_years REAL,
    experience_match TEXT NOT NULL DEFAULT '',
    skills_json TEXT NOT NULL DEFAULT '[]',
    salary TEXT NOT NULL DEFAULT '',
    posted_at TEXT NOT NULL DEFAULT '',
    apply_url TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    hr_emails_json TEXT NOT NULL DEFAULT '[]',
    hr_phones_json TEXT NOT NULL DEFAULT '[]',
    hr_name TEXT NOT NULL DEFAULT '',
    score INTEGER NOT NULL DEFAULT 0,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_jobs_category ON jobs(category);
CREATE INDEX IF NOT EXISTS idx_jobs_first_seen ON jobs(first_seen_at);

CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ran_at TEXT NOT NULL,
    total_raw INTEGER NOT NULL,
    total_matched INTEGER NOT NULL,
    new_jobs INTEGER NOT NULL,
    visa_onsite_new INTEGER NOT NULL,
    remote_new INTEGER NOT NULL,
    india_new INTEGER NOT NULL,
    contacts_found INTEGER NOT NULL,
    errors_json TEXT NOT NULL DEFAULT '[]'
);
"""


def utc_now_iso() -> str:
    """Return current UTC timestamp formatted consistently."""
    return datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _merge_unique(first: list[str], second: list[str]) -> list[str]:
    merged = list(first)
    for item in second:
        if item not in merged:
            merged.append(item)
    return merged


class JobStorage:
    """SQLite repository for QA Automation job listings and daily run logs."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(SCHEMA_SQL)
            existing_cols = {
                row["name"] for row in conn.execute("PRAGMA table_info(jobs)").fetchall()
            }
            if "employment_type" not in existing_cols:
                conn.execute(
                    "ALTER TABLE jobs ADD COLUMN employment_type TEXT NOT NULL DEFAULT 'Full-Time'"
                )
            if "is_freelance" not in existing_cols:
                conn.execute(
                    "ALTER TABLE jobs ADD COLUMN is_freelance INTEGER NOT NULL DEFAULT 0"
                )
            conn.commit()
        finally:
            conn.close()

    def upsert_jobs(self, listings: list[JobListing]) -> tuple[list[JobListing], list[JobListing]]:
        """Insert new jobs or update existing records, returning (new_jobs, existing_jobs)."""
        now_iso = utc_now_iso()
        new_jobs: list[JobListing] = []
        existing_jobs: list[JobListing] = []

        conn = self._connect()
        try:
            existing_rows = conn.execute(
                "SELECT dedup_key, company, title, location, experience_text, apply_url, source_url, "
                "first_seen_at, hr_emails_json, hr_phones_json, hr_name FROM jobs"
            ).fetchall()

            by_key: dict[str, dict[str, Any]] = {}
            by_url_role: dict[tuple[str, str], dict[str, Any]] = {}
            by_comp_role: dict[tuple[str, str], dict[str, Any]] = {}
            by_anon_sig: dict[tuple[str, str, str], dict[str, Any]] = {}

            def _index_row(rec: dict[str, Any]) -> None:
                by_key[rec["dedup_key"]] = rec
                role_core = normalize_role_core(rec["title"], rec["company"])
                comp_norm = _normalize_token(rec["company"])
                city_tok = normalize_city_token(rec["location"])
                exp_tok = normalize_exp_token(rec["experience_text"])
                url_norm = (rec["apply_url"] or rec["source_url"] or "").strip().lower().rstrip("/")
                if url_norm and role_core:
                    by_url_role.setdefault((url_norm, role_core), rec)
                if comp_norm and not is_generic_company(rec["company"]) and role_core:
                    by_comp_role.setdefault((comp_norm, role_core), rec)
                if role_core and city_tok and exp_tok:
                    existing_rec = by_anon_sig.get((role_core, city_tok, exp_tok))
                    if existing_rec is None or (
                        is_generic_company(existing_rec["company"]) and not is_generic_company(rec["company"])
                    ):
                        by_anon_sig[(role_core, city_tok, exp_tok)] = rec

            for r in existing_rows:
                _index_row(dict(r))

            for job in listings:
                role_core = normalize_role_core(job.title, job.company)
                comp_norm = _normalize_token(job.company)
                city_tok = normalize_city_token(job.location)
                exp_tok = normalize_exp_token(job.experience_text)
                url_norm = (job.apply_url or job.source_url or "").strip().lower().rstrip("/")

                matched = by_key.get(job.dedup_key)
                if matched is None and url_norm and role_core:
                    matched = by_url_role.get((url_norm, role_core))
                if matched is None and comp_norm and not is_generic_company(job.company) and role_core:
                    matched = by_comp_role.get((comp_norm, role_core))
                if matched is None and role_core and city_tok and exp_tok:
                    cand = by_anon_sig.get((role_core, city_tok, exp_tok))
                    if cand is not None and (
                        is_generic_company(job.company) or is_generic_company(cand["company"])
                    ):
                        matched = cand

                if matched is None:
                    job.is_new = True
                    job.first_seen_at = now_iso
                    job.last_seen_at = now_iso
                    conn.execute(
                        """
                        INSERT INTO jobs (
                            dedup_key, source, external_id, title, company, location, country,
                            category, work_mode, employment_type, is_freelance, visa_sponsored,
                            experience_text, min_exp_years, max_exp_years, experience_match,
                            skills_json, salary, posted_at, apply_url, source_url, description,
                            hr_emails_json, hr_phones_json, hr_name, score, first_seen_at, last_seen_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            job.dedup_key,
                            job.source,
                            job.external_id,
                            job.title,
                            job.company,
                            job.location,
                            job.country,
                            job.category.value,
                            job.work_mode,
                            job.employment_type,
                            1 if job.is_freelance else 0,
                            1 if job.visa_sponsored else 0,
                            job.experience_text,
                            job.min_exp_years,
                            job.max_exp_years,
                            job.experience_match,
                            json.dumps(job.skills),
                            job.salary,
                            job.posted_at,
                            job.apply_url,
                            job.source_url,
                            job.description[:8000],
                            json.dumps(job.hr_emails),
                            json.dumps(job.hr_phones),
                            job.hr_name,
                            job.score,
                            job.first_seen_at,
                            job.last_seen_at,
                        ),
                    )
                    _index_row(
                        {
                            "dedup_key": job.dedup_key,
                            "company": job.company,
                            "title": job.title,
                            "location": job.location,
                            "experience_text": job.experience_text,
                            "apply_url": job.apply_url,
                            "source_url": job.source_url,
                            "first_seen_at": job.first_seen_at,
                            "hr_emails_json": json.dumps(job.hr_emails),
                            "hr_phones_json": json.dumps(job.hr_phones),
                            "hr_name": job.hr_name,
                        }
                    )
                    new_jobs.append(job)
                else:
                    merged_emails = _merge_unique(json.loads(matched["hr_emails_json"]), job.hr_emails)
                    merged_phones = _merge_unique(json.loads(matched["hr_phones_json"]), job.hr_phones)
                    merged_name = job.hr_name or matched["hr_name"] or ""
                    stored_apply = str(matched["apply_url"] or "").strip()
                    if job.apply_url and is_company_apply_url(job.apply_url) and (
                        not stored_apply
                        or not is_company_apply_url(stored_apply)
                        or (
                            job.apply_url != stored_apply
                            and job.apply_url.startswith(stored_apply.rstrip("/") + "/")
                        )
                    ):
                        merged_apply = job.apply_url
                    elif stored_apply and not is_company_apply_url(stored_apply):
                        merged_apply = ""
                    else:
                        merged_apply = stored_apply or job.apply_url
                    job.is_new = False
                    job.first_seen_at = matched["first_seen_at"]
                    job.last_seen_at = now_iso
                    job.hr_emails = merged_emails
                    job.hr_phones = merged_phones
                    job.hr_name = merged_name
                    job.apply_url = merged_apply

                    conn.execute(
                        """
                        UPDATE jobs
                        SET salary = COALESCE(NULLIF(?, ''), salary),
                            apply_url = ?,
                            hr_emails_json = ?,
                            hr_phones_json = ?,
                            hr_name = ?,
                            score = MAX(score, ?),
                            last_seen_at = ?
                        WHERE dedup_key = ?
                        """,
                        (
                            job.salary,
                            merged_apply,
                            json.dumps(merged_emails),
                            json.dumps(merged_phones),
                            merged_name,
                            job.score,
                            now_iso,
                            matched["dedup_key"],
                        ),
                    )
                    matched["apply_url"] = merged_apply
                    matched["hr_emails_json"] = json.dumps(merged_emails)
                    matched["hr_phones_json"] = json.dumps(merged_phones)
                    matched["hr_name"] = merged_name
                    existing_jobs.append(job)
            conn.commit()
        finally:
            conn.close()

        return new_jobs, existing_jobs

    def record_run(
        self,
        total_raw: int,
        total_matched: int,
        new_jobs: list[JobListing],
        errors: list[str],
    ) -> None:
        """Persist summary telemetry for a collection run."""
        visa_cnt = sum(1 for j in new_jobs if j.category == JobCategory.VISA_ONSITE)
        remote_cnt = sum(1 for j in new_jobs if j.category == JobCategory.REMOTE)
        india_cnt = sum(1 for j in new_jobs if j.category == JobCategory.INDIA)
        contacts_cnt = sum(1 for j in new_jobs if j.has_hr_contact)

        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO runs (
                    ran_at, total_raw, total_matched, new_jobs,
                    visa_onsite_new, remote_new, india_new, contacts_found, errors_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    utc_now_iso(),
                    total_raw,
                    total_matched,
                    len(new_jobs),
                    visa_cnt,
                    remote_cnt,
                    india_cnt,
                    contacts_cnt,
                    json.dumps(errors),
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def get_jobs(
        self,
        *,
        category: JobCategory | None = None,
        only_with_contacts: bool = False,
        since_iso: str | None = None,
        cities: list[str] | tuple[str, ...] | None = None,
        max_age_days: int | None = None,
        limit: int = 200,
    ) -> list[JobListing]:
        """Query stored job listings ordered by recency and relevance score."""
        clauses: list[str] = []
        params: list[Any] = []

        if category is not None:
            clauses.append("category = ?")
            params.append(category.value)
        if only_with_contacts:
            clauses.append("(hr_emails_json != '[]' OR hr_phones_json != '[]')")
        if since_iso:
            clauses.append("first_seen_at >= ?")
            params.append(since_iso)

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM jobs {where} ORDER BY first_seen_at DESC, score DESC"
        if not cities and not max_age_days:
            sql += " LIMIT ?"
            params.append(limit)

        conn = self._connect()
        try:
            rows = conn.execute(sql, params).fetchall()
        finally:
            conn.close()

        listings = [self._row_to_listing(r) for r in rows]
        if max_age_days and max_age_days > 0:
            listings = [j for j in listings if is_fresh_job(j.posted_at, max_age_days=max_age_days)]
        if cities:
            listings = [j for j in listings if matches_cities(j.location, j.title, cities)]
        return listings[:limit]

    def get_stats(self) -> dict[str, Any]:
        """Return overall job counts, HR contact totals, and last run metrics."""
        conn = self._connect()
        try:
            total = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
            by_cat = {
                row["category"]: row["cnt"]
                for row in conn.execute(
                    "SELECT category, COUNT(*) AS cnt FROM jobs GROUP BY category"
                ).fetchall()
            }
            with_email = conn.execute(
                "SELECT COUNT(*) FROM jobs WHERE hr_emails_json != '[]'"
            ).fetchone()[0]
            with_phone = conn.execute(
                "SELECT COUNT(*) FROM jobs WHERE hr_phones_json != '[]'"
            ).fetchone()[0]
            with_any_contact = conn.execute(
                "SELECT COUNT(*) FROM jobs WHERE hr_emails_json != '[]' OR hr_phones_json != '[]'"
            ).fetchone()[0]
            last_run_row = conn.execute(
                "SELECT * FROM runs ORDER BY id DESC LIMIT 1"
            ).fetchone()
        finally:
            conn.close()

        return {
            "total_jobs": total,
            "by_category": by_cat,
            "with_email": with_email,
            "with_phone": with_phone,
            "with_any_contact": with_any_contact,
            "last_run": dict(last_run_row) if last_run_row else None,
        }

    @staticmethod
    def _row_to_listing(row: sqlite3.Row) -> JobListing:
        keys = set(row.keys())
        return JobListing(
            dedup_key=row["dedup_key"],
            source=row["source"],
            external_id=row["external_id"],
            title=row["title"],
            company=row["company"],
            location=row["location"],
            country=row["country"],
            category=JobCategory(row["category"]),
            work_mode=row["work_mode"],
            employment_type=row["employment_type"] if "employment_type" in keys else "Full-Time",
            is_freelance=bool(row["is_freelance"]) if "is_freelance" in keys else False,
            visa_sponsored=bool(row["visa_sponsored"]),
            experience_text=row["experience_text"],
            min_exp_years=row["min_exp_years"],
            max_exp_years=row["max_exp_years"],
            experience_match=row["experience_match"],
            skills=json.loads(row["skills_json"]),
            salary=row["salary"],
            posted_at=row["posted_at"],
            apply_url=row["apply_url"],
            source_url=row["source_url"],
            description=row["description"],
            hr_emails=json.loads(row["hr_emails_json"]),
            hr_phones=json.loads(row["hr_phones_json"]),
            hr_name=row["hr_name"],
            score=row["score"],
            is_new=False,
            first_seen_at=row["first_seen_at"],
            last_seen_at=row["last_seen_at"],
        )
