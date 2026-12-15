"""Tests for SQLite storage deduplication and Excel/CSV/Telegram report generation."""

from __future__ import annotations

from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from qa_job_hunter.models import JobCategory, JobListing, build_dedup_key  # noqa: E402
from qa_job_hunter.pitch_builder import CandidateProfile  # noqa: E402
from qa_job_hunter.reports import (  # noqa: E402
    export_csv_report,
    export_excel_report,
    format_telegram_digest,
    format_telegram_payloads,
    split_telegram_messages,
)
from qa_job_hunter.storage import JobStorage  # noqa: E402


def _sample_listing(
    key: str = "k1",
    category: JobCategory = JobCategory.VISA_ONSITE,
    emails: list[str] | None = None,
    phones: list[str] | None = None,
) -> JobListing:
    return JobListing(
        dedup_key=key,
        source="Arbeitnow",
        external_id=key,
        title="QA Automation Engineer <Playwright & Selenium>",
        company="NordicTech GmbH",
        location="Berlin, Germany" if category == JobCategory.VISA_ONSITE else "Bengaluru, India",
        country="Germany" if category == JobCategory.VISA_ONSITE else "India",
        category=category,
        work_mode="Onsite" if category != JobCategory.REMOTE else "Remote",
        visa_sponsored=(category == JobCategory.VISA_ONSITE),
        experience_text="4-5 years",
        min_exp_years=4.0,
        max_exp_years=5.0,
        experience_match="Exact/Overlap (4-5 years)",
        skills=["Playwright", "Selenium", "Python"],
        salary="EUR 65,000 - 80,000",
        posted_at="2026-12-12",
        apply_url="https://example.com/jobs/1",
        source_url="https://example.com/jobs/1",
        description="QA Automation role",
        hr_emails=[] if emails is None else emails,
        hr_phones=[] if phones is None else phones,
        hr_name="Anna Weber",
        score=80,
    )


class TestStorageAndReports(unittest.TestCase):
    def test_storage_dedup_and_contact_merging(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = JobStorage(Path(tmp) / "jobs.db")
            first = _sample_listing("k1", JobCategory.INDIA, emails=["hr@acme.in"], phones=[])
            new1, seen1 = db.upsert_jobs([first])
            self.assertEqual(len(new1), 1)
            self.assertEqual(len(seen1), 0)

            second = _sample_listing("k1", JobCategory.INDIA, emails=[], phones=["+919876543210"])
            new2, seen2 = db.upsert_jobs([second])
            self.assertEqual(len(new2), 0)
            self.assertEqual(len(seen2), 1)
            self.assertEqual(seen2[0].hr_emails, ["hr@acme.in"])
            self.assertEqual(seen2[0].hr_phones, ["+919876543210"])

            db.record_run(10, 1, new1, [])
            stats = db.get_stats()
            self.assertEqual(stats["total_jobs"], 1)
            self.assertEqual(stats["with_any_contact"], 1)
            self.assertIsNotNone(stats["last_run"])

    def test_storage_dedup_suppresses_old_hash_and_anonymized_reposts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = JobStorage(Path(tmp) / "jobs.db")
            named = _sample_listing("legacy-hash-1", JobCategory.INDIA, emails=[], phones=[])
            named.company = "Kenome"
            named.title = "QA Engineer – Kenome, Gurgaon (2–4 Years, Python)"
            named.location = "Gurgaon"
            named.experience_text = "2–4 Years"
            named.apply_url = "https://qajobsindia.com/job/kenome-gurgaon/"
            new1, _ = db.upsert_jobs([named])
            self.assertEqual(len(new1), 1)

            # Same job re-inserted with a different dedup_key and anonymized company placeholder.
            anon = _sample_listing("new-hash-2", JobCategory.INDIA, emails=["hr@kenome.in"], phones=[])
            anon.company = "Hiring Company (QAJobsIndia)"
            anon.title = "QA Engineer – Gurgaon (2–4 Years: Python, Pytest)"
            anon.location = "Gurgaon"
            anon.experience_text = "2–4 Years"
            anon.apply_url = "https://qajobsindia.com/job/anon-gurgaon/"
            new2, seen2 = db.upsert_jobs([anon])
            self.assertEqual(len(new2), 0)
            self.assertEqual(len(seen2), 1)
            self.assertEqual(seen2[0].hr_emails, ["hr@kenome.in"])
            self.assertEqual(db.get_stats()["total_jobs"], 1)

    def test_excel_csv_and_telegram_formatting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            jobs = [
                _sample_listing("v1", JobCategory.VISA_ONSITE, ["talent@nordic.de"], ["+4930123456"]),
                _sample_listing("r1", JobCategory.REMOTE, [], []),
                _sample_listing("i1", JobCategory.INDIA, ["hr@bangalore.in"], ["+919876543210"]),
            ]
            jobs[1].company = "RemoteOnlyCorp"
            jobs[1].title = "Remote QA Engineer"
            jobs[2].company = "BangaloreSoft"
            jobs[2].title = "India SDET"
            xlsx_path = export_excel_report(
                jobs,
                tmp_dir / "report.xlsx",
                generated_at="2026-12-12 09:00 IST",
                total_raw_fetched=50,
            )
            csv_path = export_csv_report(jobs, tmp_dir / "report.csv")

            self.assertTrue(xlsx_path.exists())
            self.assertTrue(zipfile.is_zipfile(xlsx_path))
            with zipfile.ZipFile(xlsx_path) as zf:
                names = zf.namelist()
                self.assertIn("xl/workbook.xml", names)
                workbook_xml = zf.read("xl/workbook.xml").decode("utf-8")
                self.assertIn("With HR Contacts", workbook_xml)
                self.assertIn("Visa Sponsored Onsite", workbook_xml)

            csv_text = csv_path.read_text(encoding="utf-8-sig")
            self.assertIn("talent@nordic.de", csv_text)
            self.assertIn("Not publicly listed", csv_text)

            msgs = format_telegram_digest(
                jobs,
                total_raw_fetched=50,
                new_only_count=3,
                timezone_name="Asia/Kolkata",
            )
            self.assertGreaterEqual(len(msgs), 1)
            full_msg = "\n".join(msgs)
            self.assertIn("&lt;Playwright &amp; Selenium&gt;", full_msg)
            self.assertIn("talent@nordic.de", full_msg)
            self.assertIn("+919876543210", full_msg)
            self.assertIn("HR-WISE JOBS", full_msg)
            self.assertIn("Job Title:", full_msg)
            self.assertIn("HR No:", full_msg)
            self.assertIn("HR Mail:", full_msg)
            self.assertIn("Description:", full_msg)
            self.assertNotIn("Excel (.xlsx) report attached", full_msg)
            self.assertTrue(all(len(m) <= 3800 for m in msgs))

            payloads = format_telegram_payloads(
                jobs,
                profile=CandidateProfile(),
                total_raw_fetched=50,
                new_only_count=3,
            )
            button_payloads = [p for p in payloads if p.inline_keyboard]
            self.assertEqual(len(button_payloads), 2)
            all_buttons = [btn["text"] for p in button_payloads for row in (p.inline_keyboard or []) for btn in row]
            self.assertIn("✉️ Send Gmail (Web)", all_buttons)
            self.assertIn("📋 Copy HR Mail", all_buttons)
            self.assertIn("💬 Send WhatsApp", all_buttons)
            self.assertTrue(any('<pre><code class="language-text">' in p.text for p in button_payloads))

            combined_payloads_text = "\n".join(p.text for p in payloads)
            self.assertEqual(sum(1 for p in payloads if "NordicTech GmbH" in p.text), 1)
            self.assertEqual(sum(1 for p in payloads if "BangaloreSoft" in p.text), 1)
            self.assertEqual(sum(1 for p in payloads if "RemoteOnlyCorp" in p.text), 1)
            self.assertEqual(combined_payloads_text.count("Job Title:"), 3)
            self.assertNotIn("Find HR on LinkedIn", combined_payloads_text)

            key_a = build_dedup_key("Siftstack", "Senior QA Automation Engineer", "India", "https://a.com")
            key_b = build_dedup_key("Siftstack", "Senior QA Automation Engineer", "Remote, India", "https://b.com")
            self.assertEqual(key_a, key_b)

    def test_legacy_db_migrates_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "legacy.db"
            conn = sqlite3.connect(db_path)
            conn.execute(
                """
                CREATE TABLE jobs (
                    dedup_key TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    external_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    company TEXT NOT NULL,
                    location TEXT NOT NULL,
                    country TEXT NOT NULL,
                    category TEXT NOT NULL,
                    work_mode TEXT NOT NULL,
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
                )
                """
            )
            conn.commit()
            conn.close()

            db = JobStorage(db_path)
            job = _sample_listing("f1", JobCategory.FREELANCE, ["hr@flex.io"], ["+919900112233"])
            job.employment_type = "Freelance / Contract"
            job.is_freelance = True
            new_jobs, _ = db.upsert_jobs([job])
            self.assertEqual(len(new_jobs), 1)
            loaded = db.get_jobs(category=JobCategory.FREELANCE)
            self.assertEqual(len(loaded), 1)
            self.assertTrue(loaded[0].is_freelance)

    def test_split_telegram_messages_respects_max_length(self) -> None:
        blocks = [f"Block {i}\n" + ("x" * 900) for i in range(10)]
        chunks = split_telegram_messages(blocks, max_len=2000)
        self.assertGreater(len(chunks), 3)
        self.assertTrue(all(len(c) <= 2000 for c in chunks))

    def test_reports_never_emit_job_portal_urls_as_apply_links(self) -> None:
        portal_job = _sample_listing(
            "portal-1",
            JobCategory.INDIA,
            emails=["ta@realcompany.in"],
            phones=["+919876500001"],
        )
        portal_job.apply_url = "https://qajobsindia.com/job/123"
        portal_job.source_url = "https://remotive.com/remote-jobs/qa/123"

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "portal_omitted.csv"
            export_csv_report([portal_job], csv_path)
            csv_text = csv_path.read_text(encoding="utf-8-sig")
            self.assertNotIn("qajobsindia.com", csv_text)
            self.assertNotIn("remotive.com", csv_text)
            self.assertIn("Apply via HR Contact (portal omitted)", csv_text)

        payloads = format_telegram_payloads(
            [portal_job],
            profile=CandidateProfile(full_name="Sachidanand Pandey"),
            total_raw_fetched=5,
            new_only_count=1,
        )
        self.assertTrue(payloads)
        for p in payloads:
            self.assertNotIn("qajobsindia.com", p.text)
            self.assertNotIn("remotive.com", p.text)
            if p.inline_keyboard:
                for row in p.inline_keyboard:
                    for btn in row:
                        url = str(btn.get("url") or "")
                        self.assertNotIn("qajobsindia.com", url)
                        self.assertNotIn("remotive.com", url)


if __name__ == "__main__":
    unittest.main()
