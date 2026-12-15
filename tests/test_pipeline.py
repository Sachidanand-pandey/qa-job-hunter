"""End-to-end integration tests for pipeline and Telegram bot command handlers."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from qa_job_hunter.bot import QATelegramBot  # noqa: E402
from qa_job_hunter.collectors.base import BaseCollector, CollectorResult  # noqa: E402
from qa_job_hunter.config import AppConfig, load_config  # noqa: E402
from qa_job_hunter.models import JobCategory, JobListing, RawJob  # noqa: E402
from qa_job_hunter.pipeline import _enrich_missing_contacts, run_pipeline  # noqa: E402
from qa_job_hunter.storage import JobStorage  # noqa: E402


class _FakeCollector(BaseCollector):
    name = "FakeBoard"

    async def collect(self, client: httpx.AsyncClient) -> CollectorResult:
        return CollectorResult(
            source=self.name,
            jobs=[
                RawJob(
                    source="FakeBoard",
                    external_id="job-visa-1",
                    title="QA Automation Engineer (4-5 yrs)",
                    company="DutchCloud B.V.",
                    location="Amsterdam, Netherlands",
                    description=(
                        "Looking for 4-5 years Playwright & Python automation engineer. "
                        "Visa sponsorship and relocation support included! "
                        "Email hr@dutchcloud.nl or call +31 20 1234567."
                    ),
                    apply_url="https://dutchcloud.example/jobs/1",
                    visa_hint=True,
                ),
                RawJob(
                    source="FakeBoard",
                    external_id="job-india-1",
                    title="SDET - Selenium / Java",
                    company="IndiaPay",
                    location="Bengaluru, India",
                    description="Requires 4 to 5 years in Selenium, RestAssured. WhatsApp +91 9811122233.",
                    apply_url="https://indiapay.example/jobs/2",
                ),
                RawJob(
                    source="FakeBoard",
                    external_id="job-remote-1",
                    title="Remote QA Automation Specialist",
                    company="GlobalTest",
                    location="Worldwide",
                    description="4+ years Cypress & Playwright.",
                    apply_url="https://globaltest.example/jobs/3",
                    remote_hint=True,
                ),
                RawJob(
                    source="FakeBoard",
                    external_id="job-freelance-1",
                    title="Freelance QA Automation Consultant",
                    company="ContractHub",
                    location="Worldwide",
                    description="3-5 years Selenium & Python. Hourly freelance contract. Contact hr@contracthub.io",
                    apply_url="https://contracthub.example/jobs/4",
                    remote_hint=True,
                    employment_type_hint="freelance",
                ),
                RawJob(
                    source="FakeBoard",
                    external_id="job-mohali-1",
                    title="QA Automation Engineer",
                    company="TricityTech",
                    location="Mohali, Punjab",
                    description="3-5 years Playwright & Java. Contact jobs@tricitytech.in",
                    apply_url="https://tricitytech.example/jobs/5",
                ),
            ],
        )


class TestPipelineAndBot(unittest.IsolatedAsyncioTestCase):
    async def test_pipeline_and_bot_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = AppConfig(
                project_root=root,
                data_dir=root / "data",
                reports_dir=root / "reports",
                db_path=root / "data" / "jobs.db",
                telegram_bot_token="123:test-token",
                telegram_chat_ids=["99999"],
                enrich_job_page_contacts=False,
            )
            cfg.data_dir.mkdir(parents=True, exist_ok=True)
            cfg.reports_dir.mkdir(parents=True, exist_ok=True)

            tg_calls: list[tuple[str, str]] = []

            def tg_handler(request: httpx.Request) -> httpx.Response:
                method = request.url.path.rsplit("/", 1)[-1]
                tg_calls.append((method, request.content.decode("utf-8", errors="ignore")))
                return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})

            with patch("qa_job_hunter.pipeline.build_collectors", return_value=[_FakeCollector()]):
                res = await run_pipeline(cfg, send_telegram=False)

            self.assertEqual(len(res.matched_jobs), 5)
            self.assertEqual(len(res.new_jobs), 5)
            self.assertIsNone(res.excel_path)
            self.assertIsNone(res.csv_path)

            bot = QATelegramBot(cfg)
            transport = httpx.MockTransport(tg_handler)
            async with httpx.AsyncClient(transport=transport) as http:
                await bot.handle_command(http, "99999", "/run")
                await bot.handle_command(http, "99999", "/freelance")
                await bot.handle_command(http, "99999", "/visa")
                await bot.handle_command(http, "99999", "/ncr")
                await bot.handle_command(http, "99999", "/city mohali")
                await bot.handle_command(http, "99999", "/contacts")
                await bot.handle_command(http, "99999", "/stats")

            methods = [m for m, _ in tg_calls]
            self.assertIn("sendMessage", methods)
            self.assertNotIn("sendDocument", methods)
            combined_payload = "\n".join(body for _, body in tg_calls)
            self.assertIn("DutchCloud", combined_payload)
            self.assertIn("ContractHub", combined_payload)
            self.assertIn("hr@dutchcloud.nl", combined_payload)
            self.assertIn("+919811122233", combined_payload)
            self.assertIn("Description:", combined_payload)
            self.assertIn("inline_keyboard", combined_payload)
            self.assertIn("mail.google.com/mail/u/0/", combined_payload)
            self.assertIn("wa.me/919811122233", combined_payload)
            self.assertIn("Sachidanand", combined_payload)
            self.assertIn("TricityTech", combined_payload)

            # City filter only scopes report_jobs without dropping other cities from DB.
            with patch("qa_job_hunter.pipeline.build_collectors", return_value=[_FakeCollector()]):
                city_res = await run_pipeline(
                    cfg,
                    send_telegram=False,
                    include_seen_in_report=True,
                    city_filters=["mohali"],
                    export_reports=True,
                )
            self.assertEqual(len(city_res.matched_jobs), 5)
            self.assertEqual([j.company for j in city_res.report_jobs], ["TricityTech"])
            self.assertIsNotNone(city_res.excel_path)
            self.assertIsNotNone(city_res.csv_path)

            # Subsequent normal run (include_seen_in_report=False) must NOT repeat already-given jobs.
            with patch("qa_job_hunter.pipeline.build_collectors", return_value=[_FakeCollector()]):
                repeat_res = await run_pipeline(cfg, send_telegram=False)
            self.assertEqual(len(repeat_res.new_jobs), 0)
            self.assertEqual(len(repeat_res.report_jobs), 0)

    def test_daily_run_time_defaults_and_normalizes_to_0540(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.dict(os.environ, {}, clear=True):
                cfg = load_config(project_root=root, env_file=root / ".env")
                self.assertEqual(cfg.daily_run_time, "05:40")

            with patch.dict(os.environ, {"DAILY_RUN_TIME": "5:40"}, clear=True):
                cfg_short = load_config(project_root=root, env_file=root / ".env")
                self.assertEqual(cfg_short.daily_run_time, "05:40")

    async def test_enrich_missing_contacts_checks_company_careers(self) -> None:
        job = JobListing(
            dedup_key="enrich-1",
            source="Ashby:acme",
            external_id="1",
            title="QA Engineer",
            company="AcmeCloud",
            location="Bengaluru, India",
            country="India",
            category=JobCategory.INDIA,
            work_mode="Onsite",
            visa_sponsored=False,
            experience_text="3-5 yrs",
            min_exp_years=3.0,
            max_exp_years=5.0,
            experience_match="Exact",
            apply_url="https://jobs.ashbyhq.com/acmecloud/1",
        )

        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if "ashbyhq.com" in url:
                return httpx.Response(
                    200,
                    headers={"content-type": "text/html"},
                    text='<a href="https://acmecloud.io">AcmeCloud</a>',
                )
            if url == "https://acmecloud.io/careers":
                return httpx.Response(
                    200,
                    headers={"content-type": "text/html"},
                    text="Talent Acquisition: Neha Kapoor - talent@acmecloud.io | +91 9811100099",
                )
            return httpx.Response(404)

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            await _enrich_missing_contacts(client, [job], max_pages=5)

        self.assertEqual(job.hr_emails, ["talent@acmecloud.io"])
        self.assertEqual(job.hr_phones, ["+919811100099"])
        self.assertEqual(job.hr_name, "Neha Kapoor")

    async def test_pipeline_upgrades_portal_jobs_to_company_sites_and_drops_portal_only_stubs(self) -> None:
        class _PortalCollector(BaseCollector):
            name = "QAJobsIndia"

            async def collect(self, client: httpx.AsyncClient) -> CollectorResult:
                return CollectorResult(
                    source=self.name,
                    jobs=[
                        RawJob(
                            source="QAJobsIndia",
                            external_id="pj-1",
                            title="QA Automation Engineer",
                            company="CARPL.ai",
                            location="Gurugram, Haryana",
                            description="3-5 years Playwright & Selenium automation experience.",
                            apply_url="https://qajobsindia.com/job/qa-carpl",
                            source_url="https://qajobsindia.com/job/qa-carpl",
                        ),
                        RawJob(
                            source="QAJobsIndia",
                            external_id="pj-2",
                            title="SDET Engineer",
                            company="Brickredsys",
                            location="Noida, UP",
                            description="4 years Java Selenium API testing.",
                            apply_url="https://qajobsindia.com/job/qa-brickredsys",
                            source_url="https://qajobsindia.com/job/qa-brickredsys",
                        ),
                        RawJob(
                            source="QAJobsIndia",
                            external_id="pj-3",
                            title="QA Test Engineer",
                            company="GhostPortal",
                            location="Bengaluru, Karnataka",
                            description="3-5 years manual and API testing.",
                            apply_url="https://qajobsindia.com/job/qa-ghost",
                            source_url="https://qajobsindia.com/job/qa-ghost",
                        ),
                    ],
                )

        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if url == "https://qajobsindia.com/job/qa-carpl":
                return httpx.Response(
                    200,
                    headers={"content-type": "text/html"},
                    text="<html><body><p>Apply on QAJobsIndia premium plan</p></body></html>",
                )
            if url == "https://carpl.ai":
                return httpx.Response(
                    200,
                    headers={"content-type": "text/html"},
                    text="<html><head><title>CARPL.ai</title></head><body><h1>CARPL.ai</h1></body></html>",
                )
            if url == "https://carpl.ai/careers":
                return httpx.Response(
                    200,
                    headers={"content-type": "text/html"},
                    text="<html><body><h1>Careers</h1><p>Open QA roles on our team.</p></body></html>",
                )
            if url == "https://qajobsindia.com/job/qa-brickredsys":
                return httpx.Response(
                    200,
                    headers={"content-type": "text/html"},
                    text="<html><body><p>Login or pay to view recruiter details</p></body></html>",
                )
            if url == "https://brickredsys.com":
                return httpx.Response(
                    200,
                    headers={"content-type": "text/html"},
                    text="<html><head><title>Brickredsys Official</title></head><body><h1>Brickredsys</h1></body></html>",
                )
            if url == "https://brickredsys.com/careers":
                return httpx.Response(
                    200,
                    headers={"content-type": "text/html"},
                    text="Talent Acquisition: Pooja Nair - ta@brickredsys.com | +91 9811122233",
                )
            if "qajobsindia.com/job/qa-ghost" in url:
                return httpx.Response(
                    200,
                    headers={"content-type": "text/html"},
                    text="<html><body><p>Paywall portal job only</p></body></html>",
                )
            return httpx.Response(404)

        real_async_client = httpx.AsyncClient
        transport = httpx.MockTransport(handler)

        def fake_async_client(*args: object, **kwargs: object) -> httpx.AsyncClient:
            return real_async_client(transport=transport)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = AppConfig(
                project_root=root,
                data_dir=root / "data",
                reports_dir=root / "reports",
                db_path=root / "data" / "jobs.db",
                enrich_job_page_contacts=True,
                send_csv_in_telegram=True,
            )
            cfg.data_dir.mkdir(parents=True, exist_ok=True)
            cfg.reports_dir.mkdir(parents=True, exist_ok=True)

            with (
                patch("qa_job_hunter.pipeline.build_collectors", return_value=[_PortalCollector()]),
                patch("qa_job_hunter.pipeline.httpx.AsyncClient", side_effect=fake_async_client),
            ):
                res = await run_pipeline(cfg, send_telegram=False, export_reports=True)

            report_by_company = {j.company: j for j in res.report_jobs}
            self.assertIn("CARPL.ai", report_by_company)
            self.assertEqual(report_by_company["CARPL.ai"].apply_url, "https://carpl.ai/careers")
            self.assertIn("Brickredsys", report_by_company)
            self.assertEqual(report_by_company["Brickredsys"].apply_url, "https://brickredsys.com/careers")
            self.assertEqual(report_by_company["Brickredsys"].hr_emails, ["ta@brickredsys.com"])
            self.assertEqual(report_by_company["Brickredsys"].hr_phones, ["+919811122233"])
            self.assertNotIn("GhostPortal", report_by_company)

            stored = JobStorage(cfg.db_path).get_jobs(limit=20)
            self.assertEqual(len(stored), 3)
            ghost_row = next(j for j in stored if j.company == "GhostPortal")
            self.assertEqual(ghost_row.apply_url, "")

            assert res.csv_path is not None
            csv_text = res.csv_path.read_text(encoding="utf-8-sig")
            self.assertNotIn("qajobsindia.com", csv_text)
            self.assertIn("https://carpl.ai/careers", csv_text)
            self.assertIn("https://brickredsys.com/careers", csv_text)
            for msg in res.telegram_messages:
                self.assertNotIn("qajobsindia.com", msg)

    async def test_free_portal_job_with_hr_email_resolves_specific_company_career_job_url(self) -> None:
        job = JobListing(
            dedup_key="qaji-free-elastiq",
            source="QAJobsIndia-Free",
            external_id="free-1",
            title="QA Engineer (Python+ Selenium Mandatory)",
            company="Elastiq",
            location="Remote, India",
            country="India",
            category=JobCategory.REMOTE,
            work_mode="Remote",
            visa_sponsored=False,
            experience_text="2-7 Years",
            min_exp_years=2.0,
            max_exp_years=7.0,
            experience_match="Exact/Overlap (2-7 Years)",
            apply_url="",
            source_url="https://qajobsindia.com/daily-qa-jobs/free-qa-jobs-14-december-2026/qa-elastiq/",
            hr_emails=["careers@elastiq.ai"],
        )

        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if "qajobsindia.com" in url:
                return httpx.Response(
                    200,
                    headers={"content-type": "text/html"},
                    text='<a href="https://www.istqb.org/">ISTQB</a><p>Other Job: hr@othercompany.com</p>',
                )
            if url == "https://elastiq.ai/careers":
                return httpx.Response(
                    200,
                    headers={"content-type": "text/html"},
                    text=(
                        "<html><head><title>Careers at Elastiq</title></head><body>"
                        '<a href="/careers/data-engineer-agentic-ai">Data Engineer</a>'
                        '<a href="/careers/quality-engineer">Engineering 2-4 yrs Quality Engineer</a>'
                        "</body></html>"
                    ),
                )
            return httpx.Response(404)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await _enrich_missing_contacts(client, [job], max_pages=5)

        self.assertEqual(job.apply_url, "https://elastiq.ai/careers/quality-engineer")
        self.assertEqual(job.hr_emails, ["careers@elastiq.ai"])


if __name__ == "__main__":
    unittest.main()
