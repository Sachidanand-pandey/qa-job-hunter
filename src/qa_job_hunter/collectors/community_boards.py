"""Additional free public job sources: Hacker News Who Is Hiring, Working Nomads, and Landing.jobs."""

from __future__ import annotations

import re

import httpx

from qa_job_hunter.collectors.base import BaseCollector, CollectorResult, get_json_safe
from qa_job_hunter.contact_extractor import html_to_text
from qa_job_hunter.models import RawJob


class HNHiringCollector(BaseCollector):
    """Collect QA/SDET postings (often with direct hiring emails) from Hacker News Who Is Hiring."""

    name = "HN-WhoIsHiring"
    SEARCH_URL = "https://hn.algolia.com/api/v1/search_by_date"

    async def collect(self, client: httpx.AsyncClient) -> CollectorResult:
        story_payload, err = await get_json_safe(
            client,
            self.SEARCH_URL,
            params={"tags": "story,author_whoishiring", "query": "who is hiring", "hitsPerPage": 2},
        )
        if err or not isinstance(story_payload, dict):
            return CollectorResult(source=self.name, error=err or "Failed to fetch HN hiring thread")

        stories = story_payload.get("hits", [])
        if not stories:
            return CollectorResult(source=self.name, jobs=[])

        jobs_by_id: dict[str, RawJob] = {}
        for story in stories[:1]:
            story_id = str(story.get("objectID") or "")
            if not story_id:
                continue
            for kw in ("QA", "SDET", "automation", "testing"):
                comments_payload, c_err = await get_json_safe(
                    client,
                    self.SEARCH_URL,
                    params={
                        "tags": f"comment,story_{story_id}",
                        "query": kw,
                        "hitsPerPage": 40,
                    },
                )
                if c_err or not isinstance(comments_payload, dict):
                    continue
                for hit in comments_payload.get("hits", []):
                    obj_id = str(hit.get("objectID") or "")
                    raw_html = str(hit.get("comment_text") or "")
                    if not obj_id or not raw_html or obj_id in jobs_by_id:
                        continue
                    plain = html_to_text(raw_html)
                    first_line = plain.splitlines()[0] if plain else ""
                    parts = [p.strip() for p in first_line.split("|") if p.strip()]
                    company = parts[0][:80] if parts else f"HN Poster ({hit.get('author') or 'team'})"
                    title = " | ".join(parts[1:3])[:120] if len(parts) > 1 else first_line[:120]
                    location = " | ".join(
                        p
                        for p in parts[1:]
                        if any(
                            tok in p.lower()
                            for tok in (
                                "remote",
                                "india",
                                "gurgaon",
                                "gurugram",
                                "noida",
                                "delhi",
                                "ncr",
                                "mohali",
                                "chandigarh",
                                "bengaluru",
                                "bangalore",
                                "pune",
                                "hyderabad",
                                "eu",
                                "uk",
                                "berlin",
                                "london",
                                "onsite",
                                "visa",
                                "relocat",
                            )
                        )
                    )
                    if not location:
                        location = first_line[:120]

                    url = f"https://news.ycombinator.com/item?id={obj_id}"
                    ext_urls = re.findall(r"https?://[^\s\"'<>]+", plain)
                    apply_url = ext_urls[0] if ext_urls else url

                    jobs_by_id[obj_id] = RawJob(
                        source=self.name,
                        external_id=obj_id,
                        title=title,
                        company=company,
                        location=location,
                        description=raw_html,
                        apply_url=apply_url,
                        source_url=url,
                        posted_at=str(hit.get("created_at") or ""),
                    )

        return CollectorResult(source=self.name, jobs=list(jobs_by_id.values()))


class WorkingNomadsCollector(BaseCollector):
    """Collect remote engineering & QA jobs from Working Nomads public feed."""

    name = "WorkingNomads"
    BASE_URL = "https://www.workingnomads.com/api/exposed_jobs/"

    async def collect(self, client: httpx.AsyncClient) -> CollectorResult:
        payload, err = await get_json_safe(client, self.BASE_URL)
        if err or not isinstance(payload, list):
            return CollectorResult(source=self.name, error=err or "Unexpected payload")

        jobs: list[RawJob] = []
        for idx, item in enumerate(payload):
            if not isinstance(item, dict):
                continue
            url = str(item.get("apply_url") or item.get("url") or item.get("job_url") or "").strip()
            tags_raw = item.get("tags") or item.get("skill_tags") or []
            if isinstance(tags_raw, str):
                tags = [t.strip() for t in tags_raw.split(",") if t.strip()]
            else:
                tags = [str(t) for t in tags_raw]

            jobs.append(
                RawJob(
                    source=self.name,
                    external_id=str(item.get("id") or url or idx),
                    title=str(item.get("title") or "").strip(),
                    company=str(item.get("company") or item.get("company_name") or "").strip(),
                    location=str(item.get("location") or item.get("eligible_location") or "Worldwide").strip(),
                    description=str(item.get("description") or ""),
                    apply_url=url,
                    source_url=str(item.get("url") or url).strip(),
                    posted_at=str(item.get("pub_date") or item.get("posted_at") or ""),
                    remote_hint=True,
                    employment_type_hint=str(item.get("employment_type") or ""),
                    tags=tags,
                )
            )
        return CollectorResult(source=self.name, jobs=jobs)


class LandingJobsCollector(BaseCollector):
    """Collect European tech & relocation/visa-sponsored roles from Landing.jobs."""

    name = "LandingJobs"
    BASE_URL = "https://landing.jobs/api/v1/jobs"

    async def collect(self, client: httpx.AsyncClient) -> CollectorResult:
        payload, err = await get_json_safe(client, self.BASE_URL, params={"limit": 50, "offset": 0})
        if err or not isinstance(payload, list):
            return CollectorResult(source=self.name, error=err or "Unexpected payload")

        jobs: list[RawJob] = []
        for item in payload:
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "").strip()
            locations = item.get("locations") or []
            if isinstance(locations, list) and locations:
                loc_parts = []
                for loc in locations:
                    if isinstance(loc, dict):
                        loc_parts.append(str(loc.get("city") or loc.get("country_code") or ""))
                    else:
                        loc_parts.append(str(loc))
                location = ", ".join(p for p in loc_parts if p) or "Europe"
            else:
                location = str(item.get("city") or item.get("country") or "Europe")

            jobs.append(
                RawJob(
                    source=self.name,
                    external_id=str(item.get("id") or url),
                    title=str(item.get("title") or "").strip(),
                    company=str(item.get("company_name") or item.get("company") or "European Tech Company").strip(),
                    location=location,
                    description=str(item.get("description") or item.get("role_description") or ""),
                    apply_url=url,
                    source_url=url,
                    posted_at=str(item.get("published_at") or item.get("created_at") or ""),
                    remote_hint=bool(item.get("remote")) if "remote" in item else None,
                    visa_hint=bool(item.get("relocation")) if "relocation" in item else None,
                    tags=[str(t) for t in (item.get("tags") or item.get("skills") or [])],
                )
            )
        return CollectorResult(source=self.name, jobs=jobs)
