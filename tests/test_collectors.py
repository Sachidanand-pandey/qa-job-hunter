"""Offline unit tests for job collectors using httpx.MockTransport."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from qa_job_hunter.collectors.arbeitnow import ArbeitnowCollector  # noqa: E402
from qa_job_hunter.collectors.ats_boards import ATSBoardsCollector  # noqa: E402
from qa_job_hunter.collectors.community_boards import (  # noqa: E402
    HNHiringCollector,
    LandingJobsCollector,
    WorkingNomadsCollector,
)
from qa_job_hunter.collectors.public_boards import (  # noqa: E402
    HimalayasCollector,
    JobicyCollector,
    RemoteOKCollector,
    RemotiveCollector,
)
from qa_job_hunter.collectors.qajobs_india import QAJobsIndiaCollector  # noqa: E402
from qa_job_hunter.collectors.rss_feeds import (  # noqa: E402
    RSSFeedsCollector,
    TelegramPublicChannelCollector,
)
from qa_job_hunter.config import RSSFeedConfig  # noqa: E402


class TestCollectors(unittest.IsolatedAsyncioTestCase):
    async def test_arbeitnow_preserves_visa_hint(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            visa_param = request.url.params.get("visa_sponsorship")
            page = request.url.params.get("page")
            if page != "1":
                return httpx.Response(200, json={"data": []})
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "slug": "qa-auto-berlin",
                            "company_name": "BerlinTech",
                            "title": "QA Automation Engineer",
                            "description": "<p>4-5 years Playwright</p>",
                            "remote": False,
                            "url": "https://arbeitnow.com/jobs/qa-auto-berlin",
                            "tags": ["qa", "playwright"],
                            "location": "Berlin, Germany",
                            "created_at": 1733900000,
                        }
                    ]
                },
            )

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            res = await ArbeitnowCollector(max_pages=1).collect(client)

        self.assertEqual(len(res.jobs), 1)
        self.assertTrue(res.jobs[0].visa_hint)
        self.assertEqual(res.jobs[0].location, "Berlin, Germany")

    async def test_remotive_and_remoteok(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if "remotive.com" in str(request.url):
                return httpx.Response(
                    200,
                    json={
                        "jobs": [
                            {
                                "id": 101,
                                "url": "https://remotive.com/job/101",
                                "title": "Senior QA Automation Engineer",
                                "company_name": "RemoteCo",
                                "publication_date": "2026-12-12T08:00:00",
                                "candidate_required_location": "Worldwide",
                                "salary": "$90k - $110k",
                                "description": "<p>Selenium 4-5 years</p>",
                                "tags": ["selenium"],
                            }
                        ]
                    },
                )
            return httpx.Response(
                200,
                json=[
                    {"legal": "RemoteOK Terms"},
                    {
                        "id": 202,
                        "position": "SDET Automation",
                        "company": "ROK Labs",
                        "location": "Worldwide",
                        "salary_min": 80000,
                        "salary_max": 100000,
                        "description": "<p>Playwright</p>",
                        "url": "https://remoteok.com/l/202",
                        "apply_url": "https://remoteok.com/apply/202",
                        "epoch": 1733900000,
                        "tags": ["qa"],
                    },
                ],
            )

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            remotive_res = await RemotiveCollector().collect(client)
            rok_res = await RemoteOKCollector().collect(client)

        self.assertEqual(len(remotive_res.jobs), 1)
        self.assertEqual(remotive_res.jobs[0].company, "RemoteCo")
        self.assertEqual(len(rok_res.jobs), 1)
        self.assertEqual(rok_res.jobs[0].title, "SDET Automation")

    async def test_ats_boards_greenhouse_lever_ashby(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            host = request.url.host
            if "greenhouse.io" in host:
                return httpx.Response(
                    200,
                    json={
                        "jobs": [
                            {
                                "id": 11,
                                "title": "QA Automation Engineer",
                                "location": {"name": "Bengaluru, India"},
                                "absolute_url": "https://boards.greenhouse.io/acme/jobs/11",
                                "updated_at": "2026-12-11T10:00:00Z",
                                "content": "<p>4-5 years</p>",
                                "departments": [{"name": "Quality"}],
                            }
                        ]
                    },
                )
            if "lever.co" in host:
                return httpx.Response(
                    200,
                    json=[
                        {
                            "id": "lev-1",
                            "text": "SDET",
                            "hostedUrl": "https://jobs.lever.co/acme/lev-1",
                            "applyUrl": "https://jobs.lever.co/acme/lev-1/apply",
                            "createdAt": 1733900000000,
                            "categories": {"location": "Amsterdam, Netherlands", "team": "QA"},
                            "workplaceType": "on-site",
                            "description": "<p>Visa sponsorship available</p>",
                        }
                    ],
                )
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "title": "Playwright Test Automation Engineer",
                            "location": "Remote - India",
                            "isListed": True,
                            "isRemote": True,
                            "workplaceType": "Remote",
                            "descriptionPlain": "4-5 years experience",
                            "publishedAt": "2026-12-12T06:00:00Z",
                            "jobUrl": "https://jobs.ashbyhq.com/acme/1",
                            "applyUrl": "https://jobs.ashbyhq.com/acme/1/apply",
                            "address": {"postalAddress": {"addressCountry": "IN"}},
                        }
                    ]
                },
            )

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            res = await ATSBoardsCollector(["acme"], ["acme"], ["acme"]).collect(client)

        self.assertEqual(len(res.jobs), 3)
        sources = {j.source for j in res.jobs}
        self.assertEqual(sources, {"Greenhouse:acme", "Lever:acme", "Ashby:acme"})

    async def test_rss_and_public_telegram_channel(self) -> None:
        rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel><title>Jobs</title>
          <item>
            <title>TestCorp: QA Automation Engineer</title>
            <link>https://example.com/rss/1</link>
            <description>4-5 years Selenium Python remote</description>
            <pubDate>Fri, 12 Dec 2026 08:00:00 GMT</pubDate>
          </item>
        </channel></rss>"""

        tg_html = """
        <div class="tgme_widget_message_wrap">
          <div class="tgme_widget_message_text">
            Hiring QA Automation Engineer (4-5 yrs) - Pune India<br/>
            Skills: Selenium, Java, RestAssured<br/>
            Send resume to hr@punetech.in or call +91 9876543210<br/>
            <a href="https://punetech.in/careers">Apply here</a>
          </div>
          <a class="tgme_widget_message_date" href="https://t.me/qachannel/42">
            <time datetime="2026-12-12T07:00:00+00:00"></time>
          </a>
        </div>"""

        def handler(request: httpx.Request) -> httpx.Response:
            if "t.me" in str(request.url):
                return httpx.Response(200, text=tg_html)
            return httpx.Response(200, text=rss_xml)

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            rss_res = await RSSFeedsCollector([RSSFeedConfig("WWR", "https://example.com/feed.rss")]).collect(client)
            tg_res = await TelegramPublicChannelCollector(["@qachannel"]).collect(client)

        self.assertEqual(len(rss_res.jobs), 1)
        self.assertEqual(rss_res.jobs[0].company, "TestCorp")
        self.assertEqual(len(tg_res.jobs), 1)
        self.assertIn("hr@punetech.in", tg_res.jobs[0].description)

    async def test_hn_workingnomads_and_landingjobs(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            url_str = str(request.url)
            if "hn.algolia.com" in url_str and "tags=story" in url_str:
                return httpx.Response(200, json={"hits": [{"objectID": "999"}]})
            if "hn.algolia.com" in url_str:
                return httpx.Response(
                    200,
                    json={
                        "hits": [
                            {
                                "objectID": "1001",
                                "author": "founder",
                                "created_at": "2026-12-12T00:00:00Z",
                                "comment_text": "CloudQA | REMOTE | QA Automation Engineer (3-5 yrs)<p>Email jobs@cloudqa.io",
                            }
                        ]
                    },
                )
            if "workingnomads.com" in url_str:
                return httpx.Response(
                    200,
                    json=[
                        {
                            "id": "wn1",
                            "title": "Software Test Engineer",
                            "company": "NomadCo",
                            "location": "Worldwide",
                            "description": "3-5 years manual and regression testing.",
                            "url": "https://workingnomads.com/jobs/1",
                        }
                    ],
                )
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 77,
                        "title": "QA Engineer",
                        "company_name": "EuroApp",
                        "locations": [{"city": "Lisbon", "country_code": "PT"}],
                        "relocation": True,
                        "description": "3-5 years Selenium & manual QA.",
                        "url": "https://landing.jobs/offers/77",
                    }
                ],
            )

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            hn_res = await HNHiringCollector().collect(client)
            wn_res = await WorkingNomadsCollector().collect(client)
            lj_res = await LandingJobsCollector().collect(client)

        self.assertEqual(len(hn_res.jobs), 1)
        self.assertEqual(hn_res.jobs[0].company, "CloudQA")
        self.assertEqual(len(wn_res.jobs), 1)
        self.assertEqual(wn_res.jobs[0].title, "Software Test Engineer")
        self.assertEqual(len(lj_res.jobs), 1)
        self.assertTrue(lj_res.jobs[0].visa_hint)

    async def test_ats_boards_workable_smartrecruiters_recruitee(self) -> None:
        detail_calls: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            url_str = str(request.url)
            if "apply.workable.com/api/v1/widget/accounts/virallens" in url_str:
                return httpx.Response(
                    200,
                    json={
                        "name": "ViralLens",
                        "jobs": [
                            {
                                "id": "wk-1",
                                "shortcode": "WK101",
                                "title": "QA Automation Engineer",
                                "department": "Engineering",
                                "employment_type": "Full-time",
                                "telecommuting": True,
                                "location": {
                                    "city": "Hyderabad",
                                    "region": "Telangana",
                                    "country": "India",
                                    "countryCode": "IN",
                                },
                                "description": "<p>3-5 years Playwright &amp; Python.</p>",
                                "url": "https://apply.workable.com/virallens/j/WK101/",
                                "published_on": "2026-12-12",
                            }
                        ],
                    },
                )
            if "api.smartrecruiters.com/v1/companies/necsoftware/postings/sr-1" in url_str:
                detail_calls.append("sr-1")
                return httpx.Response(
                    200,
                    json={
                        "postingUrl": "https://jobs.smartrecruiters.com/necsoftware/sr-1",
                        "applyUrl": "https://jobs.smartrecruiters.com/necsoftware/sr-1/apply",
                        "jobAd": {
                            "sections": {
                                "jobDescription": {"text": "<p>4 years Selenium &amp; Java testing.</p>"},
                                "qualifications": {"text": "<p>Manual and API QA required.</p>"},
                            }
                        },
                    },
                )
            if "api.smartrecruiters.com/v1/companies/necsoftware/postings/sr-nonqa" in url_str:
                detail_calls.append("sr-nonqa")
                return httpx.Response(200, json={})
            if "api.smartrecruiters.com/v1/companies/necsoftware/postings" in url_str:
                return httpx.Response(
                    200,
                    json={
                        "content": [
                            {
                                "id": "sr-1",
                                "name": "Software Test Engineer - QA",
                                "releasedDate": "2026-12-12T05:00:00Z",
                                "creator": {"name": "Ananya Sharma"},
                                "company": {"name": "NEC Software India"},
                                "location": {"city": "Pune", "region": "Maharashtra", "country": "in", "remote": False},
                                "typeOfEmployment": {"label": "Full-time"},
                                "department": {"label": "Quality Assurance"},
                            },
                            {
                                "id": "sr-nonqa",
                                "name": "Senior Accountant",
                                "location": {"city": "Mumbai", "country": "in", "remote": False},
                            },
                        ]
                    },
                )
            if "aftershoot.recruitee.com/api/offers" in url_str:
                return httpx.Response(
                    200,
                    json={
                        "offers": [
                            {
                                "id": 901,
                                "slug": "sdet-india",
                                "title": "SDET (Manual & Automation)",
                                "company_name": "Aftershoot",
                                "city": "Bengaluru",
                                "state_name": "Karnataka",
                                "country_code": "IN",
                                "remote": False,
                                "hybrid": True,
                                "description": "<p>3-5 yrs QA testing experience.</p>",
                                "requirements": "<p>Cypress and Java.</p>",
                                "careers_apply_url": "https://aftershoot.recruitee.com/o/sdet-india/c/new",
                                "employment_type_code": "fulltime",
                            }
                        ]
                    },
                )
            return httpx.Response(404)

        collector = ATSBoardsCollector(
            greenhouse_boards=[],
            lever_boards=[],
            ashby_boards=[],
            workable_boards=["virallens", "missing-wk"],
            smartrecruiters_boards=["necsoftware"],
            recruitee_boards=["aftershoot"],
        )
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            res = await collector.collect(client)

        self.assertEqual(len(res.jobs), 3)
        self.assertEqual(detail_calls, ["sr-1"])

        by_source = {job.source: job for job in res.jobs}
        wk_job = by_source["Workable:virallens"]
        self.assertIn("Hyderabad", wk_job.location)
        self.assertTrue(wk_job.remote_hint)
        self.assertEqual(wk_job.country_hint, "India")
        self.assertEqual(wk_job.posted_at, "2026-12-12")

        sr_job = by_source["SmartRecruiters:necsoftware"]
        self.assertEqual(sr_job.location, "Pune, Maharashtra, India")
        self.assertEqual(sr_job.country_hint, "India")
        self.assertIn("Recruiter: Ananya Sharma", sr_job.description)
        self.assertIn("4 years Selenium", sr_job.description)

        rec_job = by_source["Recruitee:aftershoot"]
        self.assertEqual(rec_job.location, "Bengaluru, Karnataka, India")
        self.assertEqual(rec_job.work_mode_hint, "Hybrid")
        self.assertEqual(rec_job.country_hint, "India")

    async def test_jobicy_and_himalayas_include_india_queries(self) -> None:
        seen_urls: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            url_str = str(request.url)
            seen_urls.append(url_str)
            if "jobicy.com" in url_str:
                if "geo=india" in url_str:
                    return httpx.Response(
                        200,
                        json={
                            "jobs": [
                                {
                                    "id": 501,
                                    "jobTitle": "QA Automation Engineer",
                                    "companyName": "IndiaFirst",
                                    "jobGeo": "India",
                                    "jobDescription": "3-5 years Playwright testing.",
                                    "url": "https://jobicy.com/jobs/501",
                                }
                            ]
                        },
                    )
                return httpx.Response(200, json={"jobs": []})
            return httpx.Response(200, json={"jobs": []})

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            jobicy_res = await JobicyCollector().collect(client)
            await HimalayasCollector().collect(client)

        self.assertTrue(any("geo=india" in u for u in seen_urls))
        self.assertTrue(any("query=india" in u for u in seen_urls))
        self.assertTrue(any("query=qa" in u for u in seen_urls))
        self.assertEqual(len(jobicy_res.jobs), 1)
        self.assertEqual(jobicy_res.jobs[0].location, "India")

    async def test_qajobs_india_collector_parses_ncr_mohali_and_free_emails(self) -> None:
        api_items = [
            {
                "id": 101,
                "date": "2026-12-14T13:10:00",
                "link": "https://qajobsindia.com/job/qa-engineer-noida/",
                "title": {"rendered": "QA Engineer (Manual + Automation) Job in Noida (4+ Years)"},
                "content": {
                    "rendered": (
                        '<p class="qvs-lead">QA Engineer Job in Noida : Mango Analytics is hiring a '
                        "QA Engineer (Manual + Automation) in Noida for candidates with 4+ Years of experience.</p>"
                        "<p>Selenium, Playwright, API Testing.</p>"
                        '<div id="rank-math-toc">Table of Contents Mohali and Chandigarh</div>'
                        '<div class="qvs-faq">Where is this job located? This job is based in Noida. Work type: Onsite, Automation.</div>'
                    )
                },
            },
            {
                "id": 102,
                "date": "2026-12-14T10:50:00",
                "link": "https://qajobsindia.com/job/sdet-gurugram/",
                "title": {"rendered": "SDET &#8211; Pune, Bengaluru (4&#8211;5 years)"},
                "content": {
                    "rendered": (
                        '<p class="qvs-lead">SDET: Python Automation Job in Gurugram : EPAM is hiring a SDET in Pune for candidates with 4-5 years.</p>'
                        "<p>Locations: Pune, Bengaluru, Noida/Gurugram, Mohali Interview Date: 15 Dec 2026.</p>"
                        '<div id="rank-math-toc">Table of Contents</div>'
                    )
                },
            },
        ]
        tg_html = '<a href="https://qajobsindia.com/daily-qa-jobs/free-qa-jobs-14-december-2026/">Today</a>'
        free_html = """
        <div class="job-card">
          <div>JOB 1 OF 1</div>
          <div>QA Automation Engineer</div>
          <div>NCRSoft is looking for a QA Automation Engineer to build tests.</div>
          <div>Location</div><div>Gurgaon</div>
          <div>Experience</div><div>3-5 Years</div>
          <div>Work mode</div><div>Hybrid</div>
          <div>Job description</div><div>Playwright and Java automation.</div>
          <div>HR EMAIL</div>
          <a href="mailto:hr@ncrsoft.in?subject=QA">Apply via email</a>
        </div>
        """

        def handler(request: httpx.Request) -> httpx.Response:
            url_str = str(request.url)
            if "wp-json/wp/v2/qaji_job" in url_str:
                return httpx.Response(200, json=api_items)
            if "t.me/s/dailyjobs2024" in url_str:
                return httpx.Response(200, text=tg_html)
            if "free-qa-jobs-14-december-2026" in url_str:
                return httpx.Response(200, text=free_html)
            return httpx.Response(404)

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            res = await QAJobsIndiaCollector(city_searches=("", "noida"), max_free_daily_pages=1).collect(client)

        self.assertEqual(len(res.jobs), 3)
        by_id = {j.external_id: j for j in res.jobs}
        self.assertEqual(by_id["qaji:101"].company, "Mango Analytics")
        self.assertEqual(by_id["qaji:101"].location, "Noida")
        self.assertNotIn("Mohali and Chandigarh", by_id["qaji:101"].description)
        self.assertEqual(by_id["qaji:102"].company, "EPAM")
        self.assertIn("Noida/Gurugram", by_id["qaji:102"].location)
        self.assertIn("Mohali", by_id["qaji:102"].location)
        self.assertNotIn("Interview Date", by_id["qaji:102"].location)
        free_job = next(j for j in res.jobs if j.source == "QAJobsIndia-Free")
        self.assertEqual(free_job.company, "NCRSoft")
        self.assertEqual(free_job.location, "Gurgaon")
        self.assertEqual(free_job.posted_at, "2026-12-14")
        self.assertEqual(free_job.raw_emails, ["hr@ncrsoft.in"])


if __name__ == "__main__":
    unittest.main()
