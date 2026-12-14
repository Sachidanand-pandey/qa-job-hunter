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
    """Collect openings directly from Greenhouse, Lever, Ashby, Workable, SmartRecruiters, and Recruitee boards."""

    name = "ATS-Boards"
    _COUNTRY_ISO_MAP: dict[str, str] = {
        "in": "India",
        "us": "USA",
        "gb": "United Kingdom",
        "uk": "United Kingdom",
        "de": "Germany",
        "nl": "Netherlands",
        "sg": "Singapore",
        "ca": "Canada",
        "au": "Australia",
        "ie": "Ireland",
        "fr": "France",
        "se": "Sweden",
        "ch": "Switzerland",
        "ae": "UAE",
        "pl": "Poland",
    }

    def __init__(
        self,
        greenhouse_boards: list[str],
        lever_boards: list[str],
        ashby_boards: list[str],
        workable_boards: list[str] | tuple[str, ...] = (),
        smartrecruiters_boards: list[str] | tuple[str, ...] = (),
        recruitee_boards: list[str] | tuple[str, ...] = (),
        max_concurrency: int = 6,
    ) -> None:
        self.greenhouse_boards = greenhouse_boards
        self.lever_boards = lever_boards
        self.ashby_boards = ashby_boards
        self.workable_boards = list(workable_boards)
        self.smartrecruiters_boards = list(smartrecruiters_boards)
        self.recruitee_boards = list(recruitee_boards)
        self.max_concurrency = max_concurrency

    @staticmethod
    def _clean_html_text(raw: Any) -> str:
        """Convert HTML snippets from ATS APIs into clean plain text."""
        if not raw:
            return ""
        import html as html_lib
        import re as re_lib

        text = html_lib.unescape(str(raw))
        text = re_lib.sub(
            r"<(?:br\s*/?|/p|/li|/div|/h[1-6])>", "\n", text, flags=re_lib.IGNORECASE
        )
        text = re_lib.sub(r"<[^>]+>", " ", text)
        return re_lib.sub(r"[ \t\r\f\v]+", " ", text).strip()

    @staticmethod
    def _is_candidate_qa_title(title: str) -> bool:
        """Pre-filter ATS titles for QA/SDET/testing roles before fetching job details."""
        import re as re_lib

        return bool(
            re_lib.search(
                r"(?i)(?:\bqa\b|\bsdet\b|\bqe\b|quality\s+(?:assurance|engineer|analyst|lead|manager|specialist|architect)|"
                r"\btest(?:ing|er|s)?\b|softwaretester|software\s+engineer\s+in\s+test)",
                title or "",
            )
        )

    @classmethod
    def _format_location_dict(cls, loc: Any, *, remote: bool = False) -> tuple[str, str]:
        """Format an ATS location object or string into (display_location, country_hint)."""
        if isinstance(loc, str):
            cleaned = loc.strip()
            if remote and cleaned and "remote" not in cleaned.lower():
                cleaned = f"Remote - {cleaned}"
            elif remote and not cleaned:
                cleaned = "Remote"
            return cleaned, ""
        if not isinstance(loc, dict):
            return ("Remote" if remote else ""), ""

        city = str(loc.get("city") or "").strip()
        region = str(loc.get("region") or loc.get("state") or "").strip()
        raw_country = str(loc.get("country") or loc.get("countryName") or "").strip()
        country_code = str(loc.get("countryCode") or loc.get("country_code") or "").strip()

        if raw_country and len(raw_country) == 2:
            country = cls._COUNTRY_ISO_MAP.get(raw_country.lower(), raw_country.upper())
        elif raw_country:
            country = raw_country
        elif country_code:
            country = cls._COUNTRY_ISO_MAP.get(country_code.lower(), country_code.upper())
        else:
            country = ""

        parts: list[str] = []
        for part in (city, region, country):
            if part and part not in parts:
                parts.append(part)
        location_str = ", ".join(parts)
        if remote and location_str and "remote" not in location_str.lower():
            location_str = f"Remote - {location_str}"
        elif remote and not location_str:
            location_str = "Remote"
        return location_str, country

    async def _fetch_workable(
        self,
        client: httpx.AsyncClient,
        semaphore: asyncio.Semaphore,
        board: str,
    ) -> list[RawJob]:
        async with semaphore:
            payload, err = await get_json_safe(
                client, f"https://apply.workable.com/api/v1/widget/accounts/{board}"
            )
        if err or not isinstance(payload, dict):
            return []

        jobs: list[RawJob] = []
        default_company = str(payload.get("name") or board.replace("-", " ").title()).strip()
        for item in payload.get("jobs", []):
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            if not title:
                continue
            shortcode = str(item.get("shortcode") or item.get("id") or title).strip()
            remote = bool(item.get("telecommuting"))

            loc_entries = list(item.get("locations") or [])
            if item.get("location"):
                loc_entries.insert(0, item.get("location"))
            formatted_locs: list[str] = []
            country_hint = ""
            for entry in loc_entries:
                loc_text, c_hint = self._format_location_dict(entry, remote=False)
                if loc_text and loc_text not in formatted_locs:
                    formatted_locs.append(loc_text)
                if c_hint and not country_hint:
                    country_hint = c_hint

            location_str = " / ".join(formatted_locs[:4])
            if remote and location_str and "remote" not in location_str.lower():
                location_str = f"Remote - {location_str}"
            elif remote and not location_str:
                location_str = "Remote"

            dept = str(item.get("department") or "").strip()
            jobs.append(
                RawJob(
                    source=f"Workable:{board}",
                    external_id=f"{board}:{shortcode}",
                    title=title,
                    company=default_company,
                    location=location_str,
                    description=self._clean_html_text(item.get("description") or ""),
                    apply_url=str(item.get("url") or f"https://apply.workable.com/{board}/j/{shortcode}/"),
                    source_url=f"https://apply.workable.com/{board}/",
                    posted_at=str(
                        item.get("published_at")
                        or item.get("published_on")
                        or item.get("created_at")
                        or ""
                    ),
                    remote_hint=True if remote else None,
                    employment_type_hint=str(item.get("employment_type") or ""),
                    tags=[dept] if dept else [],
                    country_hint=country_hint,
                )
            )
        return jobs

    async def _fetch_smartrecruiters(
        self,
        client: httpx.AsyncClient,
        semaphore: asyncio.Semaphore,
        board: str,
    ) -> list[RawJob]:
        async with semaphore:
            payload, err = await get_json_safe(
                client,
                f"https://api.smartrecruiters.com/v1/companies/{board}/postings",
                params={"limit": 100},
            )
        if err or not isinstance(payload, dict):
            return []

        postings = [
            p
            for p in payload.get("content", [])
            if isinstance(p, dict) and self._is_candidate_qa_title(str(p.get("name") or ""))
        ][:20]
        if not postings:
            return []

        async def _fetch_detail(item: dict[str, Any]) -> RawJob | None:
            posting_id = str(item.get("id") or "").strip()
            title = str(item.get("name") or "").strip()
            if not posting_id or not title:
                return None

            detail_url = f"https://api.smartrecruiters.com/v1/companies/{board}/postings/{posting_id}"
            async with semaphore:
                detail, detail_err = await get_json_safe(client, detail_url)
            detail_dict = detail if (not detail_err and isinstance(detail, dict)) else {}

            sections = (detail_dict.get("jobAd") or {}).get("sections") or {}
            desc_parts: list[str] = []
            creator_name = str(((item.get("creator") or {}).get("name")) or "").strip()
            if creator_name and "smartrecruiters" not in creator_name.lower():
                desc_parts.append(f"Recruiter: {creator_name}")
            for sec_key in (
                "jobDescription",
                "qualifications",
                "additionalInformation",
                "companyDescription",
            ):
                sec = sections.get(sec_key)
                if isinstance(sec, dict) and sec.get("text"):
                    cleaned = self._clean_html_text(sec.get("text"))
                    if cleaned:
                        desc_parts.append(cleaned)

            loc_obj = item.get("location") or detail_dict.get("location")
            remote = bool(loc_obj.get("remote")) if isinstance(loc_obj, dict) else False
            location_str, country_hint = self._format_location_dict(loc_obj, remote=remote)
            company = str(
                ((item.get("company") or {}).get("name"))
                or ((detail_dict.get("company") or {}).get("name"))
                or board.replace("-", " ").title()
            ).strip()
            emp_type = str(((item.get("typeOfEmployment") or {}).get("label")) or "").strip()
            dept = str(((item.get("department") or {}).get("label")) or "").strip()
            apply_url = str(
                detail_dict.get("applyUrl")
                or detail_dict.get("postingUrl")
                or f"https://jobs.smartrecruiters.com/{board}/{posting_id}"
            )
            return RawJob(
                source=f"SmartRecruiters:{board}",
                external_id=f"{board}:{posting_id}",
                title=title,
                company=company,
                location=location_str,
                description="\n\n".join(desc_parts),
                apply_url=apply_url,
                source_url=str(detail_dict.get("postingUrl") or f"https://jobs.smartrecruiters.com/{board}"),
                posted_at=str(item.get("releasedDate") or ""),
                remote_hint=True if remote else None,
                employment_type_hint=emp_type,
                tags=[dept] if dept else [],
                country_hint=country_hint,
            )

        detailed = await asyncio.gather(*(_fetch_detail(p) for p in postings))
        return [job for job in detailed if job is not None]

    async def _fetch_recruitee(
        self,
        client: httpx.AsyncClient,
        semaphore: asyncio.Semaphore,
        board: str,
    ) -> list[RawJob]:
        async with semaphore:
            payload, err = await get_json_safe(
                client, f"https://{board}.recruitee.com/api/offers"
            )
        if err or not isinstance(payload, dict):
            return []

        jobs: list[RawJob] = []
        for item in payload.get("offers", []):
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            if not title:
                continue
            offer_id = str(item.get("id") or item.get("slug") or title).strip()
            company = str(item.get("company_name") or board.replace("-", " ").title()).strip()
            remote = bool(item.get("remote"))
            hybrid = bool(item.get("hybrid"))
            loc_dict = {
                "city": item.get("city"),
                "region": item.get("state_name") or item.get("state_code"),
                "country": item.get("country") or "",
                "countryCode": item.get("country_code") or "",
            }
            location_str, country_hint = self._format_location_dict(loc_dict, remote=remote)
            if not location_str and item.get("location"):
                location_str = str(item.get("location")).strip()
                if remote and "remote" not in location_str.lower():
                    location_str = f"Remote - {location_str}"

            desc_parts = [
                self._clean_html_text(item.get("description") or ""),
                self._clean_html_text(item.get("requirements") or ""),
            ]
            description = "\n\n".join(part for part in desc_parts if part)
            slug = str(item.get("slug") or offer_id)
            apply_url = str(
                item.get("careers_apply_url")
                or item.get("careers_url")
                or f"https://{board}.recruitee.com/o/{slug}"
            )
            tags = [str(t) for t in (item.get("tags") or []) if t]
            if item.get("department"):
                tags.append(str(item["department"]))
            work_mode_hint = "Remote" if remote else ("Hybrid" if hybrid else "")
            jobs.append(
                RawJob(
                    source=f"Recruitee:{board}",
                    external_id=f"{board}:{offer_id}",
                    title=title,
                    company=company,
                    location=location_str,
                    description=description,
                    apply_url=apply_url,
                    source_url=str(item.get("careers_url") or f"https://{board}.recruitee.com"),
                    posted_at=str(item.get("published_at") or item.get("created_at") or ""),
                    remote_hint=True if remote else None,
                    work_mode_hint=work_mode_hint,
                    employment_type_hint=str(item.get("employment_type_code") or ""),
                    tags=tags,
                    country_hint=country_hint,
                )
            )
        return jobs

    async def collect(self, client: httpx.AsyncClient) -> CollectorResult:
        semaphore = asyncio.Semaphore(self.max_concurrency)
        tasks = [
            self._fetch_greenhouse(client, semaphore, board) for board in self.greenhouse_boards
        ] + [
            self._fetch_lever(client, semaphore, board) for board in self.lever_boards
        ] + [
            self._fetch_ashby(client, semaphore, board) for board in self.ashby_boards
        ] + [
            self._fetch_workable(client, semaphore, board) for board in self.workable_boards
        ] + [
            self._fetch_smartrecruiters(client, semaphore, board)
            for board in self.smartrecruiters_boards
        ] + [
            self._fetch_recruitee(client, semaphore, board) for board in self.recruitee_boards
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
