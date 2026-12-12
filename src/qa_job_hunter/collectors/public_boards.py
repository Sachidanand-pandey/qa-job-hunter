"""Remotive, Jobicy, RemoteOK, Himalayas, and The Muse free public API collectors."""

from __future__ import annotations

import httpx

from qa_job_hunter.collectors.base import (
    BaseCollector,
    CollectorResult,
    epoch_to_iso,
    format_salary_range,
    get_json_safe,
)
from qa_job_hunter.models import RawJob


class RemotiveCollector(BaseCollector):
    """Collect remote QA & automation engineering jobs from Remotive."""

    name = "Remotive"
    BASE_URL = "https://remotive.com/api/remote-jobs"

    async def collect(self, client: httpx.AsyncClient) -> CollectorResult:
        jobs_by_id: dict[str, RawJob] = {}
        errors: list[str] = []

        for params in (
            {"category": "qa"},
            {"category": "software-dev", "search": "automation"},
            {"search": "sdet"},
            {"search": "qa freelance"},
        ):
            payload, err = await get_json_safe(client, self.BASE_URL, params=params)
            if err:
                errors.append(err)
                continue
            for item in (payload or {}).get("jobs", []):
                job_id = str(item.get("id") or item.get("url") or "")
                if not job_id or job_id in jobs_by_id:
                    continue
                jobs_by_id[job_id] = RawJob(
                    source=self.name,
                    external_id=job_id,
                    title=str(item.get("title") or "").strip(),
                    company=str(item.get("company_name") or "").strip(),
                    location=str(item.get("candidate_required_location") or "Worldwide").strip(),
                    description=str(item.get("description") or ""),
                    apply_url=str(item.get("url") or "").strip(),
                    source_url=str(item.get("url") or "").strip(),
                    posted_at=str(item.get("publication_date") or ""),
                    salary=str(item.get("salary") or "").strip(),
                    remote_hint=True,
                    employment_type_hint=str(item.get("job_type") or "").strip(),
                    tags=[str(t) for t in (item.get("tags") or [])],
                )

        err_msg = "; ".join(errors) if (errors and not jobs_by_id) else None
        return CollectorResult(source=self.name, jobs=list(jobs_by_id.values()), error=err_msg)


class JobicyCollector(BaseCollector):
    """Collect remote QA/tech listings from Jobicy public v2 API."""

    name = "Jobicy"
    BASE_URL = "https://jobicy.com/api/v2/remote-jobs"

    async def collect(self, client: httpx.AsyncClient) -> CollectorResult:
        jobs_by_id: dict[str, RawJob] = {}
        errors: list[str] = []

        for params in (
            {"count": 100, "tag": "qa"},
            {"count": 100, "industry": "engineering"},
            {"count": 50, "geo": "india"},
        ):
            payload, err = await get_json_safe(client, self.BASE_URL, params=params)
            if err:
                errors.append(err)
                continue
            for item in (payload or {}).get("jobs", []):
                job_id = str(item.get("id") or item.get("url") or "")
                if not job_id or job_id in jobs_by_id:
                    continue
                salary = format_salary_range(
                    item.get("salaryMin"),
                    item.get("salaryMax"),
                    str(item.get("salaryCurrency") or ""),
                    str(item.get("salaryPeriod") or ""),
                )
                jobs_by_id[job_id] = RawJob(
                    source=self.name,
                    external_id=job_id,
                    title=str(item.get("jobTitle") or "").strip(),
                    company=str(item.get("companyName") or "").strip(),
                    location=str(item.get("jobGeo") or "Worldwide").strip(),
                    description=str(item.get("jobDescription") or item.get("jobExcerpt") or ""),
                    apply_url=str(item.get("url") or "").strip(),
                    source_url=str(item.get("url") or "").strip(),
                    posted_at=str(item.get("pubDate") or ""),
                    salary=salary,
                    remote_hint=True,
                    employment_type_hint=", ".join(str(jt) for jt in (item.get("jobType") or [])),
                    tags=[str(t) for t in (item.get("jobIndustry") or [])],
                )

        err_msg = "; ".join(errors) if (errors and not jobs_by_id) else None
        return CollectorResult(source=self.name, jobs=list(jobs_by_id.values()), error=err_msg)


class RemoteOKCollector(BaseCollector):
    """Collect remote tech & QA jobs from RemoteOK public JSON feed."""

    name = "RemoteOK"
    BASE_URL = "https://remoteok.com/api"

    async def collect(self, client: httpx.AsyncClient) -> CollectorResult:
        payload, err = await get_json_safe(client, self.BASE_URL)
        if err or not isinstance(payload, list):
            return CollectorResult(source=self.name, error=err or "Unexpected payload")

        jobs: list[RawJob] = []
        for item in payload:
            if not isinstance(item, dict):
                continue
            title = str(item.get("position") or item.get("title") or "").strip()
            if not title:
                # Index 0 is metadata/legal terms.
                continue
            salary = format_salary_range(
                item.get("salary_min"),
                item.get("salary_max"),
                str(item.get("salary_currency") or "USD"),
                "year",
            )
            apply_url = str(item.get("apply_url") or item.get("url") or "").strip()
            source_url = str(item.get("url") or apply_url).strip()
            jobs.append(
                RawJob(
                    source=self.name,
                    external_id=str(item.get("id") or item.get("slug") or source_url),
                    title=title,
                    company=str(item.get("company") or "").strip(),
                    location=str(item.get("location") or "Worldwide").strip(),
                    description=str(item.get("description") or ""),
                    apply_url=apply_url,
                    source_url=source_url,
                    posted_at=str(item.get("date") or epoch_to_iso(item.get("epoch"))),
                    salary=salary,
                    remote_hint=True,
                    tags=[str(t) for t in (item.get("tags") or [])],
                )
            )
        return CollectorResult(source=self.name, jobs=jobs)


class HimalayasCollector(BaseCollector):
    """Collect remote jobs (including Worldwide/India restrictions) from Himalayas."""

    name = "Himalayas"
    SEARCH_URL = "https://himalayas.app/jobs/api/search"
    FEED_URL = "https://himalayas.app/jobs/api"

    async def collect(self, client: httpx.AsyncClient) -> CollectorResult:
        jobs_by_id: dict[str, RawJob] = {}
        errors: list[str] = []

        endpoints: list[tuple[str, dict[str, str | int]]] = [
            (self.SEARCH_URL, {"query": "qa automation", "limit": 50}),
            (self.SEARCH_URL, {"query": "sdet", "limit": 50}),
            (self.SEARCH_URL, {"query": "india", "limit": 50}),
            (self.SEARCH_URL, {"query": "qa", "limit": 50}),
            (self.FEED_URL, {"limit": 100}),
        ]

        for url, params in endpoints:
            payload, err = await get_json_safe(client, url, params=params)
            if err:
                errors.append(err)
                continue
            items = payload.get("jobs", []) if isinstance(payload, dict) else []
            for item in items:
                job_id = str(item.get("id") or item.get("guid") or item.get("applicationLink") or "")
                if not job_id or job_id in jobs_by_id:
                    continue
                company_val = item.get("company")
                if isinstance(company_val, dict):
                    company = str(company_val.get("name") or "")
                else:
                    company = str(company_val or item.get("companyName") or "")

                restrictions = item.get("locationRestrictions") or []
                if item.get("worldwide"):
                    location = "Worldwide"
                elif restrictions:
                    location = ", ".join(str(r) for r in restrictions)
                else:
                    location = "Remote"

                salary = format_salary_range(
                    item.get("salaryMin") or item.get("minSalary"),
                    item.get("salaryMax") or item.get("maxSalary"),
                    str(item.get("salaryCurrency") or item.get("currency") or ""),
                )
                apply_url = str(item.get("applicationLink") or item.get("guid") or "").strip()
                jobs_by_id[job_id] = RawJob(
                    source=self.name,
                    external_id=job_id,
                    title=str(item.get("title") or "").strip(),
                    company=company.strip(),
                    location=location,
                    description=str(item.get("description") or ""),
                    apply_url=apply_url,
                    source_url=str(item.get("guid") or apply_url).strip(),
                    posted_at=str(item.get("pubDate") or item.get("publishedAt") or ""),
                    salary=salary,
                    remote_hint=True,
                    employment_type_hint=str(item.get("employmentType") or "").strip(),
                    tags=[str(c) for c in (item.get("categories") or [])],
                )

        err_msg = "; ".join(errors) if (errors and not jobs_by_id) else None
        return CollectorResult(source=self.name, jobs=list(jobs_by_id.values()), error=err_msg)


class TheMuseCollector(BaseCollector):
    """Collect QA roles (onsite/remote/global) from The Muse public jobs API."""

    name = "TheMuse"
    BASE_URL = "https://www.themuse.com/api/public/jobs"

    def __init__(self, max_pages: int = 3) -> None:
        self.max_pages = max_pages

    async def collect(self, client: httpx.AsyncClient) -> CollectorResult:
        jobs: list[RawJob] = []
        errors: list[str] = []

        for page in range(self.max_pages):
            payload, err = await get_json_safe(
                client,
                self.BASE_URL,
                params={"category": "Quality Assurance", "page": page},
            )
            if err:
                errors.append(err)
                break
            results = (payload or {}).get("results", [])
            if not results:
                break
            for item in results:
                locs = [str(loc.get("name") or "") for loc in (item.get("locations") or [])]
                location = ", ".join(loc for loc in locs if loc) or "Unspecified"
                company = str((item.get("company") or {}).get("name") or "").strip()
                landing = str((item.get("refs") or {}).get("landing_page") or "").strip()
                levels = [str(lv.get("name") or "") for lv in (item.get("levels") or [])]
                jobs.append(
                    RawJob(
                        source=self.name,
                        external_id=str(item.get("id") or landing),
                        title=str(item.get("name") or "").strip(),
                        company=company,
                        location=location,
                        description=str(item.get("contents") or ""),
                        apply_url=landing,
                        source_url=landing,
                        posted_at=str(item.get("publication_date") or ""),
                        remote_hint=True if "flexible / remote" in location.lower() or "remote" in location.lower() else None,
                        tags=levels,
                    )
                )

        err_msg = "; ".join(errors) if (errors and not jobs) else None
        return CollectorResult(source=self.name, jobs=jobs, error=err_msg)
