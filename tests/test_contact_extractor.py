"""Unit tests for HR / recruiter email, phone, and name extraction."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from qa_job_hunter.contact_extractor import (  # noqa: E402
    company_origin_from_emails,
    discover_ats_job_url,
    discover_company_origin_by_name,
    extract_company_origin,
    extract_contacts_from_text,
    extract_direct_apply_url,
    extract_matching_job_url,
    fetch_company_recruiting_contacts,
    is_company_apply_url,
    is_direct_ats_url,
    is_job_portal_url,
    select_company_apply_url,
)


class TestContactExtractor(unittest.TestCase):
    def test_extracts_hr_emails_phones_and_recruiter_name(self) -> None:
        html_body = """
        <div>
          <p>We are hiring a QA Automation Engineer (4-5 yrs) in Bengaluru.</p>
          <p>Recruiter: Priya Sharma</p>
          <p>Send resume to <a href="mailto:hr@techindia.in">hr@techindia.in</a>
             or careers@techindia.in. Never email noreply@techindia.in or logo@example.com.</p>
          <p>WhatsApp / Call HR: +91 98765 43210 or Mobile: 9123456789</p>
          <p>Berlin office phone: <a href="tel:+493012345678">+49 30 12345678</a></p>
        </div>
        """
        info = extract_contacts_from_text(html_body)
        self.assertIn("hr@techindia.in", info.emails)
        self.assertIn("careers@techindia.in", info.emails)
        self.assertNotIn("noreply@techindia.in", info.emails)
        self.assertNotIn("logo@example.com", info.emails)
        self.assertIn("+919876543210", info.phones)
        self.assertIn("9123456789", info.phones)
        self.assertIn("+493012345678", info.phones)
        self.assertEqual(info.recruiter_name, "Priya Sharma")

    def test_ignores_dummy_numbers_and_assets(self) -> None:
        text = """
        <p>Contact phone: 9999999999 or 1234567890</p>
        <img src="banner@2x.png" />
        <p>Privacy contact: privacy@company.com, support asset@sentry.io</p>
        """
        info = extract_contacts_from_text(text)
        self.assertEqual(info.phones, [])
        self.assertEqual(info.emails, [])

    def test_extracts_jsonld_contacts(self) -> None:
        html_doc = """
        <html><head>
        <script type="application/ld+json">
        {
          "@context": "https://schema.org/",
          "@type": "JobPosting",
          "hiringOrganization": {"name": "EuroQA", "email": "talent@euroqa.de", "telephone": "+49 30 5556677"}
        }
        </script>
        </head><body><p>QA Automation Engineer</p></body></html>
        """
        info = extract_contacts_from_text(html_doc)
        self.assertIn("talent@euroqa.de", info.emails)
        self.assertIn("+49305556677", info.phones)

    def test_extracts_obfuscated_emails_and_whatsapp_links(self) -> None:
        raw_post = (
            "Reach HR via hr [at] mytechindia [dot] in or message "
            "<a href='https://wa.me/919876501234'>WhatsApp HR</a> "
            "(ignore support@jobicy.com and sales@mytechindia.in)."
        )
        info = extract_contacts_from_text(raw_post)
        self.assertIn("hr@mytechindia.in", info.emails)
        self.assertNotIn("support@jobicy.com", info.emails)
        self.assertNotIn("sales@mytechindia.in", info.emails)
        self.assertIn("+919876501234", info.phones)


class TestCompanyContactDiscovery(unittest.IsolatedAsyncioTestCase):
    async def test_discovers_company_careers_talent_email(self) -> None:
        ats_html = (
            '<html><body><a href="https://www.linkedin.com/company/acmetech">LI</a>'
            '<a href="https://acmetech.io/about">About AcmeTech</a></body></html>'
        )
        origin = extract_company_origin(ats_html, "https://jobs.ashbyhq.com/acmetech/123")
        self.assertEqual(origin, "https://acmetech.io")

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/careers":
                return httpx.Response(
                    200,
                    headers={"content-type": "text/html"},
                    text=(
                        "<p>Talent Acquisition Lead: Riya Verma</p>"
                        "<p>Email <a href='mailto:talent@acmetech.io'>talent@acmetech.io</a> "
                        "or sales@acmetech.io</p>"
                    ),
                )
            return httpx.Response(404)

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            assert origin is not None
            info = await fetch_company_recruiting_contacts(client, origin)

        self.assertEqual(info.emails, ["talent@acmetech.io"])
        self.assertEqual(info.recruiter_name, "Riya Verma")

    def test_decodes_cfemail_and_prioritizes_ta_prefix(self) -> None:
        html_doc = (
            'Sales: <a href="mailto:info@carpl.ai">info</a> '
            'Talent Acquisition: <span class="__cf_email__" data-cfemail="5521341536342725397b343c">[protected]</span> '
            'or talentacquisition@carpl.ai'
        )
        info = extract_contacts_from_text(html_doc)
        self.assertIn("ta@carpl.ai", info.emails)
        self.assertIn("talentacquisition@carpl.ai", info.emails)
        self.assertLess(info.emails.index("ta@carpl.ai"), info.emails.index("info@carpl.ai"))

    def test_url_classification_and_direct_apply_extraction(self) -> None:
        self.assertTrue(is_job_portal_url("https://qajobsindia.com/job/qa-1"))
        self.assertTrue(is_job_portal_url("https://remotive.com/remote-jobs/qa/123"))
        self.assertFalse(is_company_apply_url("https://qajobsindia.com/job/qa-1"))
        self.assertTrue(is_direct_ats_url("https://jobs.lever.co/carpl/123"))
        self.assertTrue(is_company_apply_url("https://jobs.lever.co/carpl/123"))
        self.assertTrue(is_company_apply_url("https://carpl.ai/careers"))
        self.assertTrue(is_company_apply_url("https://forms.gle/abc123"))
        self.assertEqual(
            select_company_apply_url("https://qajobsindia.com/job/qa-1", "https://carpl.ai/careers"),
            "https://carpl.ai/careers",
        )
        self.assertEqual(select_company_apply_url("https://qajobsindia.com/job/qa-1", ""), "")

        portal_html = (
            '<a href="https://qajobsindia.com/pricing">Premium</a>'
            '<a href="https://doubleclick.net/ad">Ad</a>'
            '<a href="https://jobs.lever.co/carpl/qa-engineer">Apply on Company Site</a>'
        )
        extracted = extract_direct_apply_url(portal_html, "https://qajobsindia.com/job/1", "CARPL.ai")
        self.assertEqual(extracted, "https://jobs.lever.co/carpl/qa-engineer")

    async def test_discovers_company_origin_by_name_and_returns_careers_apply_url(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if url == "https://carpl.ai":
                return httpx.Response(
                    200,
                    headers={"content-type": "text/html"},
                    text="<html><head><title>CARPL.ai - Medical Imaging AI</title></head><body><h1>CARPL.ai</h1></body></html>",
                )
            if url == "https://carpl.ai/careers":
                return httpx.Response(
                    200,
                    headers={"content-type": "text/html"},
                    text="<html><body><h1>Careers at CARPL</h1><p>Explore open QA & AI engineering roles with our team.</p></body></html>",
                )
            if url == "https://fakefirm.com":
                return httpx.Response(
                    200,
                    headers={"content-type": "text/html"},
                    text="<html><head><title>Domain for sale - Buy now</title></head><body>Unrelated parked page</body></html>",
                )
            return httpx.Response(404)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            origin = await discover_company_origin_by_name(client, "CARPL.ai")
            self.assertEqual(origin, "https://carpl.ai")
            self.assertIsNone(await discover_company_origin_by_name(client, "FakeFirm"))

            info = await fetch_company_recruiting_contacts(client, "https://carpl.ai")
            self.assertEqual(info.emails, [])
            self.assertEqual(info.company_apply_url, "https://carpl.ai/careers")

    async def test_blocks_istqb_hijack_matches_exact_job_and_avoids_plain_homepage(self) -> None:
        qaji_html = (
            '<a href="https://t.me/dailyjobs2024">Join Telegram</a>'
            '<a href="https://www.istqb.org/">ISTQB</a>'
            '<a href="https://qajobsindia.com/view-plans/">Unlock</a>'
        )
        self.assertFalse(is_company_apply_url("https://www.istqb.org/"))
        self.assertIsNone(extract_direct_apply_url(qaji_html, "https://qajobsindia.com/job/qa-1", "CARPL.ai"))
        self.assertIsNone(extract_company_origin(qaji_html, "https://qajobsindia.com/job/qa-1", "CARPL.ai"))
        self.assertEqual(company_origin_from_emails(["user@gmail.com", "careers@elastiq.ai"]), "https://elastiq.ai")

        careers_html = (
            '<html><head><title>Careers at Elastiq</title></head><body>'
            '<a href="/services/automation-testing">Automation Testing Service</a>'
            '<a href="/careers/full-stack-developer-generative-ai">Full Stack Developer</a>'
            '<a href="/careers/quality-engineer">Mid-Level 2-4 years Quality Engineer</a>'
            "</body></html>"
        )
        matched_url = extract_matching_job_url(
            careers_html, "https://elastiq.ai/careers/", "QA Engineer (Python+ Selenium Mandatory)"
        )
        self.assertEqual(matched_url, "https://elastiq.ai/careers/quality-engineer")

        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if url == "https://plainco.com/":
                return httpx.Response(
                    200,
                    headers={"content-type": "text/html"},
                    text="<html><head><title>PlainCo Home</title></head><body><p>Enterprise consulting services.</p></body></html>",
                )
            if url == "https://linkageit.com/":
                return httpx.Response(
                    200,
                    headers={"content-type": "text/html"},
                    text='<html><head><title>LinkageIT</title></head><body><a href="https://linkageit.proteammate.com/careers">Career</a></body></html>',
                )
            if url == "https://linkageit.proteammate.com/careers":
                return httpx.Response(
                    200,
                    headers={"content-type": "text/html"},
                    text="<html><head><title>Careers - LinkageIT</title></head><body><h1>Open Roles</h1></body></html>",
                )
            if url == "https://api.smartrecruiters.com/v1/companies/testingxperts/postings":
                return httpx.Response(
                    200,
                    json={
                        "content": [
                            {"id": "qa-99", "name": "QA Test Engineer - Gurugram", "company": {"identifier": "TestingXperts"}}
                        ]
                    },
                )
            return httpx.Response(404)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            plain_info = await fetch_company_recruiting_contacts(client, "https://plainco.com")
            self.assertIsNone(plain_info.company_apply_url)

            linkage_info = await fetch_company_recruiting_contacts(client, "https://linkageit.com")
            self.assertEqual(linkage_info.company_apply_url, "https://linkageit.proteammate.com/careers")

            ats_url = await discover_ats_job_url(client, "TestingXperts", "QA Test Engineer - Gurugram")
            self.assertEqual(ats_url, "https://jobs.smartrecruiters.com/TestingXperts/qa-99")


if __name__ == "__main__":
    unittest.main()
