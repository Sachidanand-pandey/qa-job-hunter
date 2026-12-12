"""Unit tests for HR / recruiter email, phone, and name extraction."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from qa_job_hunter.contact_extractor import extract_contacts_from_text  # noqa: E402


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
            "<a href='https://wa.me/919876501234'>WhatsApp HR</a>"
        )
        info = extract_contacts_from_text(raw_post)
        self.assertIn("hr@mytechindia.in", info.emails)
        self.assertIn("+919876501234", info.phones)


if __name__ == "__main__":
    unittest.main()
