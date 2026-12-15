"""Unit tests for candidate profile loading and Gmail / WhatsApp compose URLs."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from qa_job_hunter.models import JobCategory, JobListing  # noqa: E402
from qa_job_hunter.pitch_builder import (  # noqa: E402
    CandidateProfile,
    build_email_content,
    build_gmail_compose_url,
    build_job_inline_keyboard,
    build_whatsapp_url,
    load_candidate_profile,
    normalize_whatsapp_digits,
)


def _sample_job() -> JobListing:
    return JobListing(
        dedup_key="job-pitch-1",
        source="Greenhouse:onetrust",
        external_id="1",
        title="Senior QA Automation Engineer",
        company="OneTrust",
        location="Bengaluru, India",
        country="India",
        category=JobCategory.INDIA,
        work_mode="Onsite",
        visa_sponsored=False,
        experience_text="3-5 years",
        min_exp_years=3.0,
        max_exp_years=5.0,
        experience_match="Exact/Overlap (3-5 years)",
        skills=["Selenium", "Java", "Cypress", "TestNG"],
        apply_url="https://job-boards.greenhouse.io/onetrust/jobs/1",
        hr_emails=["askrecruiting@onetrust.com"],
        hr_phones=["9876543210"],
        hr_name="Priya Sharma",
    )


class TestPitchBuilder(unittest.TestCase):
    def test_loads_sachidanand_profile_from_config(self) -> None:
        profile_path = Path(__file__).resolve().parents[1] / "config" / "candidate_profile.json"
        profile = load_candidate_profile(profile_path)
        self.assertEqual(profile.full_name, "Sachidanand Pandey")
        self.assertEqual(profile.email, "sachinbst41@gmail.com")
        self.assertIn("8808185568", profile.phone)
        self.assertIn("Selenium WebDriver", profile.core_skills)

    def test_builds_valid_gmail_compose_and_whatsapp_urls(self) -> None:
        profile_path = Path(__file__).resolve().parents[1] / "config" / "candidate_profile.json"
        profile = load_candidate_profile(profile_path)
        job = _sample_job()

        gmail_url = build_gmail_compose_url(job, profile)
        self.assertTrue(gmail_url.startswith("https://mail.google.com/mail/u/0/?"))
        self.assertNotIn(" ", gmail_url)
        self.assertLessEqual(len(gmail_url), 1400)

        parsed = urlparse(gmail_url)
        qs = parse_qs(parsed.query)
        self.assertEqual(qs["view"], ["cm"])
        self.assertEqual(qs["tf"], ["1"])
        self.assertEqual(qs["fs"], ["1"])
        self.assertEqual(qs["to"], ["askrecruiting@onetrust.com"])
        self.assertIn("Sachidanand Pandey", qs["su"][0])
        self.assertIn("Senior QA Automation Engineer", qs["su"][0])
        self.assertIn("Dear Priya Sharma,", qs["body"][0])
        self.assertIn("Infosys", qs["body"][0])
        self.assertIn("Selenium WebDriver", qs["body"][0])
        self.assertIn("sachinbst41@gmail.com", qs["body"][0])

        self.assertEqual(normalize_whatsapp_digits("9876543210"), "919876543210")
        self.assertEqual(normalize_whatsapp_digits("+49 30 1234567"), "49301234567")

        wa_url = build_whatsapp_url(job, profile)
        assert wa_url is not None
        self.assertTrue(wa_url.startswith("https://wa.me/919876543210?text="))
        self.assertNotIn(" ", wa_url)
        self.assertLessEqual(len(wa_url), 900)

        keyboard = build_job_inline_keyboard(job, profile)
        button_texts = [btn["text"] for row in keyboard for btn in row]
        self.assertIn("✉️ Send Gmail (Web)", button_texts)
        self.assertIn("📋 Copy HR Mail", button_texts)
        self.assertIn("💬 Send WhatsApp", button_texts)
        self.assertIn("📋 Copy HR No", button_texts)
        self.assertIn("🔗 Apply / View Full Job", button_texts)
        self.assertNotIn("🔍 Find HR on LinkedIn", button_texts)
        self.assertIn("Immediate Joiner", qs["su"][0])
        self.assertIn("Immediate Joiner", qs["body"][0])

    def test_generates_unique_job_specific_mail_content(self) -> None:
        profile_path = Path(__file__).resolve().parents[1] / "config" / "candidate_profile.json"
        profile = load_candidate_profile(profile_path)

        banking_job = _sample_job()
        banking_job.title = "SDET - Banking Payments"
        banking_job.company = "FinBank"
        banking_job.description = "Banking payments automation with Selenium, Java, and Cucumber BDD."

        cypress_job = _sample_job()
        cypress_job.title = "Freelance QA Automation (Cypress)"
        cypress_job.company = "ShopEcom"
        cypress_job.category = JobCategory.FREELANCE
        cypress_job.is_freelance = True
        cypress_job.skills = ["Cypress", "JavaScript/TS"]
        cypress_job.description = "E-commerce B2B automation in Cypress and JavaScript."

        subj_bank, body_bank = build_email_content(banking_job, profile)
        subj_cyp, body_cyp = build_email_content(cypress_job, profile)

        self.assertIn("Dear Priya Sharma,\n\n", body_bank)
        self.assertIn("\n\nBest regards,\nSachidanand Pandey", body_bank)
        self.assertEqual(body_bank.count("JIRA"), 1)
        self.assertLessEqual(len(body_bank), 750)
        self.assertLessEqual(len(body_cyp), 750)
        self.assertNotEqual(subj_bank, subj_cyp)
        self.assertNotEqual(body_bank, body_cyp)
        self.assertIn("NatWest", body_bank)
        self.assertIn("Immediate Joiner", body_bank)
        self.assertIn("Septa", body_cyp)
        self.assertIn("freelance/contract", body_cyp.lower())

        manual_job = _sample_job()
        manual_job.title = "Manual QA Software Test Engineer"
        manual_job.company = "PureQuality"
        manual_job.skills = ["Manual/Regression", "JIRA/ALM"]
        manual_job.description = "3-5 years manual functional, exploratory, UAT, smoke and sanity testing."
        subj_manual, body_manual = build_email_content(manual_job, profile)
        self.assertEqual(body_manual.count("JIRA"), 1)
        self.assertIn("Immediate Joiner", subj_manual)
        self.assertIn("manual, functional", body_manual)

    def test_inline_keyboard_omits_third_party_portal_apply_button(self) -> None:
        profile = CandidateProfile(full_name="Sachidanand Pandey")
        job = _sample_job()
        job.apply_url = "https://qajobsindia.com/job/qa-automation"
        job.source_url = "https://remotive.com/remote-jobs/qa/42"
        rows = build_job_inline_keyboard(job, profile)
        urls = [str(btn.get("url") or "") for row in rows for btn in row]
        self.assertTrue(any("mail.google.com" in u for u in urls))
        self.assertTrue(any("wa.me" in u for u in urls))
        self.assertFalse(any("qajobsindia.com" in u or "remotive.com" in u for u in urls))

        job.apply_url = "https://company.com/careers/qa-42"
        rows_direct = build_job_inline_keyboard(job, profile)
        urls_direct = [str(btn.get("url") or "") for row in rows_direct for btn in row]
        self.assertIn("https://company.com/careers/qa-42", urls_direct)


if __name__ == "__main__":
    unittest.main()
