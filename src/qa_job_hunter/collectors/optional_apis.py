"""Optional free-tier API collectors (Adzuna, RapidAPI JSearch, SerpAPI Google Jobs)."""

from __future__ import annotations

import httpx

from qa_job_hunter.collectors.base import (
    BaseCollector,
    CollectorResult,
    format_salary_range,
    get_json_safe,
)
from qa_job_hunter.models import RawJob


class AdzunaCollector(BaseCollector):
    """Optional Adzuna collector (India, UK, Germany, Netherlands, Singapore, etc.)."""

    name = "Adzuna"

    def __init__(self, app_id: str, app_key: str, countries: list[str]) -> None:
        self.app_id = app_id
        self.app_key = app_key
        self.countries = countries

    async def collect(self, client: httpx.AsyncClient) -> CollectorResult:
        if not self.app_id or not self.app_key:
            return CollectorResult(source=self.name, jobs=[])

        jobs_by_id: dict[str, RawJob] = {}
        errors: list[str] = []

        for country in self.countries:
            code = country.lower().strip()
            for what in ("QA Automation", "SDET"):
                url = f"https://api.adzuna.com/v1/api/jobs/{code}/search/1"
                params = {
                    "app_id": self.app_id,
                    "app_key": self.app_key,
                    "results_per_page": 25,
                    "what": what,
                    "content-type": "application/json",
                }
                payload, err = await get_json_safe(client, url, params=params)
                if err:
                    errors.append(f"{code}: {err}")
                    continue
                for item in (payload or {}).get("results", []):
                    job_id = f"{code}:{item.get('id') or item.get('redirect_url')}"
                    if job_id in jobs_by_id:
                        continue
                    company = str((item.get("company") or {}).get("display_name") or "").strip()
                    location = str((item.get("location") or {}).get("display_name") or code.upper()).strip()
                    salary = format_salary_range(item.get("salary_min"), item.get("salary_max"))
                    apply_url = str(item.get("redirect_url") or "").strip()
                    jobs_by_id[job_id] = RawJob(
                        source=f"Adzuna-{code.upper()}",
                        external_id=job_id,
                        title=str(item.get("title") or "").strip(),
                        company=company,
                        location=location,
                        description=str(item.get("description") or ""),
                        apply_url=apply_url,
                        source_url=apply_url,
                        posted_at=str(item.get("created") or ""),
                        salary=salary,
                        country_hint=code.upper(),
                    )

        err = "; ".join(errors) if (errors and not jobs_by_id) else None
        return CollectorResult(source=self.name, jobs=list(jobs_by_id.values()), error=err)


class JSearchCollector(BaseCollector):
    """Optional RapidAPI JSearch collector (aggregates Google Jobs / LinkedIn / Naukri / Indeed)."""

    name = "JSearch"
    BASE_URL = "https://jsearch.p.rapidapi.com/search"

    def __init__(self, api_key: str, queries: dict[str, list[str]]) -> None:
        self.api_key = api_key
        self.queries = queries

    async def collect(self, client: httpx.AsyncClient) -> CollectorResult:
        if not self.api_key:
            return CollectorResult(source=self.name, jobs=[])

        headers = {
            "X-RapidAPI-Key": self.api_key,
            "X-RapidAPI-Host": "jsearch.p.rapidapi.com",
        }
        jobs_by_id: dict[str, RawJob] = {}
        errors: list[str] = []

        flat_queries = [
            (bucket, q)
            for bucket, q_list in self.queries.items()
            for q in q_list[:2]
        ]

        for bucket, query in flat_queries:
            params: dict[str, str | int] = {
                "query": query,
                "page": 1,
                "num_pages": 1,
                "date_posted": "week",
            }
            if bucket == "remote":
                params["remote_jobs_only"] = "true"
            if bucket == "india":
                params["country"] = "in"

            payload, err = await get_json_safe(client, self.BASE_URL, params=params, headers=headers)
            if err:
                errors.append(err)
                continue
            for item in (payload or {}).get("data", []):
                job_id = str(item.get("job_id") or item.get("job_apply_link") or "")
                if not job_id or job_id in jobs_by_id:
                    continue
                loc_parts = [
                    str(item.get("job_city") or ""),
                    str(item.get("job_state") or ""),
                    str(item.get("job_country") or ""),
                ]
                location = str(item.get("job_location") or ", ".join(p for p in loc_parts if p)).strip()
                salaries = item.get("job_salaries") or []
                salary = ""
                if salaries and isinstance(salaries, list):
                    s0 = salaries[0]
                    salary = format_salary_range(
                        s0.get("min_salary"),
                        s0.get("max_salary"),
                        str(s0.get("currency") or ""),
                        str(s0.get("period") or ""),
                    )
                publisher = str(item.get("job_publisher") or "Google Jobs")
                apply_url = str(item.get("job_apply_link") or "").strip()
                jobs_by_id[job_id] = RawJob(
                    source=f"JSearch:{publisher}",
                    external_id=job_id,
                    title=str(item.get("job_title") or "").strip(),
                    company=str(item.get("employer_name") or "").strip(),
                    location=location,
                    description=str(item.get("job_description") or ""),
                    apply_url=apply_url,
                    source_url=apply_url,
                    posted_at=str(item.get("job_posted_at_datetime_utc") or ""),
                    salary=salary,
                    remote_hint=bool(item.get("job_is_remote")) if "job_is_remote" in item else None,
                    employment_type_hint=str(item.get("job_employment_type") or "").strip(),
                    country_hint=str(item.get("job_country") or ""),
                    tags=[str(s) for s in (item.get("job_required_skills") or [])],
                )

        err = "; ".join(errors) if (errors and not jobs_by_id) else None
        return CollectorResult(source=self.name, jobs=list(jobs_by_id.values()), error=err)


class SerpAPIJobsCollector(BaseCollector):
    """Optional SerpAPI Google Jobs collector."""

    name = "SerpAPI-GoogleJobs"
    BASE_URL = "https://serpapi.com/search.json"

    def __init__(self, api_key: str, queries: dict[str, list[str]]) -> None:
        self.api_key = api_key
        self.queries = queries

    async def collect(self, client: httpx.AsyncClient) -> CollectorResult:
        if not self.api_key:
            return CollectorResult(source=self.name, jobs=[])

        jobs_by_id: dict[str, RawJob] = {}
        errors: list[str] = []

        for bucket, q_list in self.queries.items():
            for query in q_list[:1]:
                params = {
                    "engine": "google_jobs",
                    "q": query,
                    "api_key": self.api_key,
                    "hl": "en",
                }
                if bucket == "india":
                    params["gl"] = "in"
                payload, err = await get_json_safe(client, self.BASE_URL, params=params)
                if err:
                    errors.append(err)
                    continue
                for item in (payload or {}).get("jobs_results", []):
                    job_id = str(item.get("job_id") or item.get("share_link") or "")
                    if not job_id or job_id in jobs_by_id:
                        continue
                    apply_options = item.get("apply_options") or []
                    apply_url = str(
                        (apply_options[0].get("link") if apply_options else "")
                        or item.get("share_link")
                        or ""
                    ).strip()
                    detected = item.get("detected_extensions") or {}
                    jobs_by_id[job_id] = RawJob(
                        source=f"GoogleJobs:{item.get('via') or 'SerpAPI'}",
                        external_id=job_id,
                        title=str(item.get("title") or "").strip(),
                        company=str(item.get("company_name") or "").strip(),
                        location=str(item.get("location") or "").strip(),
                        description=str(item.get("description") or ""),
                        apply_url=apply_url,
                        source_url=str(item.get("share_link") or apply_url).strip(),
                        posted_at=str(detected.get("posted_at") or ""),
                        salary=str(detected.get("salary") or ""),
                    )

        err = "; ".join(errors) if (errors and not jobs_by_id) else None
        return CollectorResult(source=self.name, jobs=list(jobs_by_id.values()), error=err)
