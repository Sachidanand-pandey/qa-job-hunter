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
from qa_job_hunter.collectors.public_boards import RemoteOKCollector, RemotiveCollector  # noqa: E402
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


if __name__ == "__main__":
    unittest.main()
