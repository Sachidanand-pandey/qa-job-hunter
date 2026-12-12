"""Public ATS board collectors (Greenhouse, Lever, Ashby) requiring no API keys."""

from __future__ import annotations

import asyncio

import httpx

from qa_job_hunter.collectors.base import (
    BaseCollector,
    CollectorResult,
    epoch_to_iso,
    format_salary_range,
    get_json_safe,
)
from qa_job_hunter.models import RawJob


def _display_company_name(slug: str) -> str:
    return slug.replace("-", " ").replace("_", " ").strip().title()


class ATSBoardsCollector(BaseCollector):
    """Collect openings directly from company Greenhouse, Lever, and Ashby boards."""

    name = "ATS-Boards"

    def __init__(
        self,
        greenhouse_boards: list[str],
        lever_boards: list[str],
        ashby_boards: list[str],
        max_concurrency: int = 6,
    ) -> None:
        self.greenhouse_boards = greenhouse_boards
        self.lever_boards = lever_boards
        self.ashby_boards = ashby_boards
        self.max_concurrency = max_concurrency

    async def collect(self, client: httpx.AsyncClient) -> CollectorResult:
        semaphore = asyncio.Semaphore(self.max_concurrency)
        tasks = [
            self._fetch_greenhouse(client, semaphore, board) for board in self.greenhouse_boards
        ] + [
            self._fetch_lever(client, semaphore, board) for board in self.lever_boards
        ] + [
            self._fetch_ashby(client, semaphore, board) for board in self.ashby_boards
        ]

        results = await asyncio.gather(*tasks, return_exceptions=True)
        jobs: list[RawJob] = []
        active_boards = 0
        for res in results:
            if isinstance(res, list) and res:
                active_boards += 1
                jobs.extend(res)

        err = None if active_boards > 0 or not tasks else "No ATS boards returned listings"
        return CollectorResult(source=self.name, jobs=jobs, error=err)

    async def _fetch_greenhouse(
        self,
        client: httpx.AsyncClient,
        semaphore: asyncio.Semaphore,
        board: str,
    ) -> list[RawJob]:
        url = f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs"
        async with semaphore:
            payload, err = await get_json_safe(client, url, params={"content": "true"})
        if err or not isinstance(payload, dict):
            return []

        company = _display_company_name(board)
        jobs: list[RawJob] = []
        for item in payload.get("jobs", []):
            loc_obj = item.get("location") or {}
            location = str(loc_obj.get("name") or "").strip()
            departments = [str(d.get("name") or "") for d in (item.get("departments") or [])]
            abs_url = str(item.get("absolute_url") or "").strip()
            jobs.append(
                RawJob(
                    source=f"Greenhouse:{board}",
                    external_id=str(item.get("id") or abs_url),
                    title=str(item.get("title") or "").strip(),
                    company=company,
                    location=location,
                    description=str(item.get("content") or ""),
                    apply_url=abs_url,
                    source_url=abs_url,
                    posted_at=str(item.get("updated_at") or ""),
                    tags=[d for d in departments if d],
                )
            )
        return jobs

    async def _fetch_lever(
        self,
        client: httpx.AsyncClient,
        semaphore: asyncio.Semaphore,
        site: str,
    ) -> list[RawJob]:
        url = f"https://api.lever.co/v0/postings/{site}"
        async with semaphore:
            payload, err = await get_json_safe(client, url, params={"mode": "json"})
        if err or not isinstance(payload, list):
            return []

        company = _display_company_name(site)
        jobs: list[RawJob] = []
        for item in payload:
            cats = item.get("categories") or {}
            location = str(cats.get("location") or "").strip()
            workplace = str(item.get("workplaceType") or "").strip()
            list_sections = "\n".join(
                f"{sec.get('text', '')}\n{sec.get('content', '')}"
                for sec in (item.get("lists") or [])
                if isinstance(sec, dict)
            )
            description = "\n".join(
                part
                for part in (
                    str(item.get("description") or item.get("descriptionPlain") or ""),
                    list_sections,
                    str(item.get("additional") or item.get("additionalPlain") or ""),
                )
                if part
            )
            salary_obj = item.get("salaryRange") or {}
            salary = format_salary_range(
                salary_obj.get("min"),
                salary_obj.get("max"),
                str(salary_obj.get("currency") or ""),
                str(salary_obj.get("interval") or ""),
            )
            if not salary:
                salary = str(item.get("salaryDescriptionPlain") or "").strip()

            apply_url = str(item.get("applyUrl") or item.get("hostedUrl") or "").strip()
            jobs.append(
                RawJob(
                    source=f"Lever:{site}",
                    external_id=str(item.get("id") or apply_url),
                    title=str(item.get("text") or "").strip(),
                    company=company,
                    location=location,
                    description=description,
                    apply_url=apply_url,
                    source_url=str(item.get("hostedUrl") or apply_url).strip(),
                    posted_at=epoch_to_iso(item.get("createdAt")),
                    salary=salary,
                    remote_hint=True if workplace.lower() == "remote" else None,
                    work_mode_hint=workplace,
                    employment_type_hint=str(cats.get("commitment") or "").strip(),
                    tags=[str(cats.get("team") or ""), str(cats.get("department") or "")],
                )
            )
        return jobs

    async def _fetch_ashby(
        self,
        client: httpx.AsyncClient,
        semaphore: asyncio.Semaphore,
        board: str,
    ) -> list[RawJob]:
        url = f"https://api.ashbyhq.com/posting-api/job-board/{board}"
        async with semaphore:
            payload, err = await get_json_safe(client, url, params={"includeCompensation": "true"})
        if err or not isinstance(payload, dict):
            return []

        company = _display_company_name(board)
        jobs: list[RawJob] = []
        for item in payload.get("jobs", []):
            if item.get("isListed") is False:
                continue
            secondary = [
                str(sec.get("location") or "")
                for sec in (item.get("secondaryLocations") or [])
                if isinstance(sec, dict)
            ]
            primary_loc = str(item.get("location") or "").strip()
            all_locs = [loc for loc in [primary_loc, *secondary] if loc]
            location = ", ".join(dict.fromkeys(all_locs))
            postal = ((item.get("address") or {}).get("postalAddress") or {})
            country_hint = str(postal.get("addressCountry") or "").strip()

            comp = item.get("compensation") or {}
            salary = str(
                comp.get("scrapeableCompensationSalarySummary")
                or comp.get("compensationTierSummary")
                or ""
            ).strip()

            workplace = str(item.get("workplaceType") or "").strip()
            apply_url = str(item.get("applyUrl") or item.get("jobUrl") or "").strip()
            jobs.append(
                RawJob(
                    source=f"Ashby:{board}",
                    external_id=str(item.get("jobUrl") or item.get("title") or apply_url),
                    title=str(item.get("title") or "").strip(),
                    company=company,
                    location=location,
                    description=str(item.get("descriptionHtml") or item.get("descriptionPlain") or ""),
                    apply_url=apply_url,
                    source_url=str(item.get("jobUrl") or apply_url).strip(),
                    posted_at=str(item.get("publishedAt") or ""),
                    salary=salary,
                    remote_hint=bool(item.get("isRemote")) if "isRemote" in item else None,
                    work_mode_hint=workplace,
                    employment_type_hint=str(item.get("employmentType") or "").strip(),
                    country_hint=country_hint,
                    tags=[str(item.get("department") or ""), str(item.get("team") or "")],
                )
            )
        return jobs
