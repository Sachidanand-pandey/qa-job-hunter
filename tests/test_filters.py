"""Unit tests for QA Automation role, experience, and location/visa filtering."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from qa_job_hunter.filters import (  # noqa: E402
    DEFAULT_TARGET_CITIES,
    analyze_experience,
    classify_location_and_visa,
    evaluate_raw_job,
    is_fresh_job,
    is_qa_automation_role,
    matches_cities,
)
from qa_job_hunter.models import JobCategory, RawJob  # noqa: E402


class TestFilters(unittest.TestCase):
    def test_role_matching_accepts_qa_automation_manual_and_software_test(self) -> None:
        self.assertTrue(is_qa_automation_role("Senior QA Automation Engineer", "Playwright and Java"))
        self.assertTrue(is_qa_automation_role("SDET II", "Build API and UI test automation"))
        self.assertTrue(is_qa_automation_role("Software Test Engineer", "Functional and regression testing of web apps."))
        self.assertTrue(is_qa_automation_role("Manual QA Tester", "Execute manual test cases, JIRA, regression & UAT."))
        self.assertTrue(is_qa_automation_role("Senior QA Engineer (Manual)", "API testing and regression suites."))
        self.assertTrue(
            is_qa_automation_role(
                "QA Engineer",
                "Develop automated tests using Selenium WebDriver and Pytest in CI/CD.",
            )
        )

    def test_role_matching_rejects_non_software_roles(self) -> None:
        self.assertFalse(is_qa_automation_role("Marketing Automation Specialist", "HubSpot campaigns"))
        self.assertFalse(is_qa_automation_role("Industrial Automation Engineer", "PLC SCADA systems"))
        self.assertFalse(
            is_qa_automation_role("QA Specialist", "GMP pharmaceutical compliance and FDA audits")
        )
        self.assertFalse(
            is_qa_automation_role("Manufacturing Quality Engineer", "CNC welding inspection")
        )
        self.assertFalse(
            is_qa_automation_role(
                "Senior React Full-stack Developer",
                "Collaborate closely with QA automation engineers and SDETs on React apps.",
            )
        )

    def test_experience_matching_3_to_5_years(self) -> None:
        self.assertTrue(analyze_experience("QA Automation", "Need 3-5 years in Selenium").matched)
        self.assertTrue(analyze_experience("QA Automation", "Need 4-5 years in Selenium").matched)
        self.assertTrue(analyze_experience("SDET", "3 to 6 yrs of test automation experience").matched)
        self.assertTrue(analyze_experience("QA Engineer", "Minimum 3+ years of Playwright").matched)
        self.assertTrue(analyze_experience("QA Engineer", "Minimum 4+ years of Playwright").matched)
        self.assertFalse(analyze_experience("QA Automation", "1-2 years experience required").matched)
        self.assertFalse(analyze_experience("QA Automation", "6+ years of experience required").matched)
        self.assertFalse(analyze_experience("QA Automation", "8+ years of experience required").matched)
        self.assertFalse(analyze_experience("QA Automation Intern", "3 years? No, internship").matched)
        self.assertFalse(analyze_experience("Director of QA", "Lead global QA").matched)

    def test_classify_visa_onsite_india_and_remote(self) -> None:
        visa_job = RawJob(
            source="Arbeitnow",
            external_id="1",
            title="QA Automation Engineer",
            company="EuroTech GmbH",
            location="Berlin, Germany",
            description="Join onsite in Berlin. Full visa sponsorship and relocation package provided.",
            apply_url="https://example.com/1",
            visa_hint=True,
        )
        visa_loc = classify_location_and_visa(visa_job, visa_job.description)
        self.assertEqual(visa_loc.category, JobCategory.VISA_ONSITE)
        self.assertTrue(visa_loc.visa_sponsored)
        self.assertEqual(visa_loc.country, "Germany")

        india_job = RawJob(
            source="Greenhouse:browserstack",
            external_id="2",
            title="SDET - Automation",
            company="BrowserStack",
            location="Mumbai, India",
            description="4-5 years Selenium & Java.",
            apply_url="https://example.com/2",
        )
        india_loc = classify_location_and_visa(india_job, india_job.description)
        self.assertEqual(india_loc.category, JobCategory.INDIA)
        self.assertEqual(india_loc.country, "India")

        remote_job = RawJob(
            source="Remotive",
            external_id="3",
            title="Playwright QA Automation Engineer",
            company="GlobalSoft",
            location="Worldwide",
            description="Fully remote role for 4-5 years experience.",
            apply_url="https://example.com/3",
            remote_hint=True,
        )
        remote_loc = classify_location_and_visa(remote_job, remote_job.description)
        self.assertEqual(remote_loc.category, JobCategory.REMOTE)

    def test_rejects_negative_visa_and_us_only_remote(self) -> None:
        no_visa = RawJob(
            source="Test",
            external_id="4",
            title="QA Automation Engineer",
            company="LocalCorp",
            location="Austin, TX, USA",
            description="4-5 years Selenium. Onsite. No visa sponsorship available.",
            apply_url="https://example.com/4",
            visa_hint=True,
        )
        matched, _, _, _, _ = evaluate_raw_job(no_visa)
        self.assertFalse(matched)

        us_only_remote = RawJob(
            source="Remotive",
            external_id="5",
            title="QA Automation Engineer",
            company="USCorp",
            location="USA Only",
            description="4-5 years Playwright. Remote in US only.",
            apply_url="https://example.com/5",
            remote_hint=True,
        )
        matched_us, _, _, _, _ = evaluate_raw_job(us_only_remote)
        self.assertFalse(matched_us)

        latam_remote = RawJob(
            source="Jobicy",
            external_id="6",
            title="Senior QA Engineer - LATAM",
            company="Lifted",
            location="LATAM",
            description="5+ years Playwright and Selenium.",
            apply_url="https://example.com/6",
            remote_hint=True,
        )
        matched_latam, _, _, _, _ = evaluate_raw_job(latam_remote)
        self.assertFalse(matched_latam)

        india_multi_remote = RawJob(
            source="Ashby:siftstack",
            external_id="7",
            title="Senior QA Automation Engineer",
            company="Siftstack",
            location="Mexico, Brazil, India, Costa Rica",
            description="5+ years Playwright and Python.",
            apply_url="https://example.com/7",
            remote_hint=True,
        )
        matched_multi, _, loc_multi, _, _ = evaluate_raw_job(india_multi_remote)
        self.assertTrue(matched_multi)
        self.assertEqual(loc_multi.category, JobCategory.REMOTE)
        self.assertEqual(loc_multi.country, "India")

    def test_expanded_india_states_and_hubs(self) -> None:
        for location_text in (
            "CBD, Andhra Pradesh",
            "Faridabad, Haryana",
            "Pan India",
            "Lucknow, Uttar Pradesh",
            "India - Manesar",
            "Delhi/NCR",
            "SAS Nagar, Punjab",
            "Zirakpur, Punjab",
        ):
            job = RawJob(
                source="SmartRecruiters:necsoftware",
                external_id=location_text,
                title="QA Engineer",
                company="HiddenIndiaCo",
                location=location_text,
                description="4 years Selenium and Manual QA testing.",
                apply_url="https://example.com/in",
            )
            loc = classify_location_and_visa(job, job.description)
            self.assertEqual(loc.category, JobCategory.INDIA, msg=location_text)
            self.assertEqual(loc.country, "India", msg=location_text)

    def test_ncr_and_mohali_city_matching_and_philippines_ncr_guard(self) -> None:
        self.assertTrue(matches_cities("Gurugram, Haryana, India", "", list(DEFAULT_TARGET_CITIES)))
        self.assertTrue(matches_cities("India - Manesar", "", ["gurgaon"]))
        self.assertTrue(matches_cities("Sector 63, Noida", "", ["noida"]))
        self.assertTrue(matches_cities("New Delhi, DL, India", "", ["delhi ncr"]))
        self.assertTrue(matches_cities("SAS Nagar, Punjab", "", ["mohali"]))
        self.assertTrue(matches_cities("Zirakpur, Punjab", "", ["mohali"]))
        self.assertFalse(matches_cities("Bengaluru, India", "", list(DEFAULT_TARGET_CITIES)))

        ph_ncr = RawJob(
            source="Test",
            external_id="ph-ncr",
            title="QA Engineer",
            company="ManilaCo",
            location="Manila, NCR, Philippines",
            description="4 years Playwright.",
            apply_url="https://example.com/ph",
        )
        ph_loc = classify_location_and_visa(ph_ncr, ph_ncr.description)
        self.assertNotEqual(ph_loc.country, "India")

    def test_freshness_filter_rejects_old_postings(self) -> None:
        now = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
        self.assertTrue(is_fresh_job("2026-12-12 09:40 UTC", max_age_days=14, now=now))
        self.assertTrue(is_fresh_job("Sat, 12 Dec 2026 18:33:29 +0000", max_age_days=14, now=now))
        self.assertTrue(is_fresh_job("", max_age_days=14, now=now))
        self.assertFalse(is_fresh_job("2015-11-21T11:54:41.000Z", max_age_days=14, now=now))
        self.assertFalse(is_fresh_job("2026-11-15T10:00:00Z", max_age_days=14, now=now))
        self.assertTrue(is_fresh_job("2026-11-15T10:00:00Z", max_age_days=0, now=now))

        stale_job = RawJob(
            source="SmartRecruiters:vizexperts",
            external_id="old-1",
            title="QA Engineer - GIS",
            company="VizExperts",
            location="New Delhi, DL, India",
            description="3-5 years Python and Playwright.",
            apply_url="https://example.com/old",
            posted_at="2015-11-21T11:54:41.000Z",
        )
        matched, _, _, _, _ = evaluate_raw_job(stale_job, max_age_days=14, now=now)
        self.assertFalse(matched)

    def test_freelance_vs_permanent_contract(self) -> None:
        freelance_job = RawJob(
            source="Remotive",
            external_id="f1",
            title="Freelance QA Automation Engineer",
            company="FlexQA",
            location="Worldwide",
            description="3-5 years Playwright & Cypress hourly contractor role.",
            apply_url="https://example.com/f1",
            remote_hint=True,
            employment_type_hint="freelance",
        )
        matched_f, _, loc_f, _, _ = evaluate_raw_job(freelance_job)
        self.assertTrue(matched_f)
        self.assertEqual(loc_f.category, JobCategory.FREELANCE)
        self.assertTrue(loc_f.is_freelance)

        permanent_eu = RawJob(
            source="Arbeitnow",
            external_id="p1",
            title="QA Automation Engineer",
            company="BerlinGmbH",
            location="Berlin, Germany",
            description="3-5 years Selenium. Permanent contract with visa sponsorship and relocation.",
            apply_url="https://example.com/p1",
            visa_hint=True,
        )
        matched_p, _, loc_p, _, _ = evaluate_raw_job(permanent_eu)
        self.assertTrue(matched_p)
        self.assertEqual(loc_p.category, JobCategory.VISA_ONSITE)
        self.assertFalse(loc_p.is_freelance)

    def test_language_filter_keeps_english_hindi_and_rejects_mandatory_german(self) -> None:
        english_eu = RawJob(
            source="Arbeitnow",
            external_id="lang1",
            title="QA Automation Engineer",
            company="EuroEnglish",
            location="Berlin, Germany",
            description=(
                "3-5 years Playwright & Python. Visa sponsorship provided. "
                "Working language is English; German is a plus."
            ),
            apply_url="https://example.com/lang1",
            visa_hint=True,
        )
        matched_en, _, _, _, _ = evaluate_raw_job(english_eu)
        self.assertTrue(matched_en)

        german_required = RawJob(
            source="Arbeitnow",
            external_id="lang2",
            title="QA Automation Engineer",
            company="DeutschCorp",
            location="Munich, Germany",
            description=(
                "3-5 years Selenium. Visa sponsorship provided. "
                "Fluent German (C1) and English required."
            ),
            apply_url="https://example.com/lang2",
            visa_hint=True,
        )
        matched_de, _, _, _, _ = evaluate_raw_job(german_required)
        self.assertFalse(matched_de)

        german_post = RawJob(
            source="Arbeitnow",
            external_id="lang3",
            title="QA Automation Engineer",
            company="FirmaGmbH",
            location="Hamburg, Germany",
            description="Wir suchen einen QA Automation Engineer. Deine Aufgaben: Testautomatisierung, Berufserfahrung 3-5 Jahre.",
            apply_url="https://example.com/lang3",
            visa_hint=True,
        )
        matched_post, _, _, _, _ = evaluate_raw_job(german_post)
        self.assertFalse(matched_post)


if __name__ == "__main__":
    unittest.main()
