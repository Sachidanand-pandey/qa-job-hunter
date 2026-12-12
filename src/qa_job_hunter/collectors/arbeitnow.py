"""Arbeitnow free public job board collector (supports visa_sponsorship filter)."""

from __future__ import annotations

import httpx

from qa_job_hunter.collectors.base import BaseCollector, CollectorResult, epoch_to_iso, get_json_safe
from qa_job_hunter.models import RawJob


class ArbeitnowCollector(BaseCollector):
    """Collect European/international visa-sponsored and remote jobs from Arbeitnow."""

    name = "Arbeitnow"
    BASE_URL = "https://www.arbeitnow.com/api/job-board-api"

    def __init__(self, max_pages: int = 3) -> None:
        self.max_pages = max_pages

    async def collect(self, client: httpx.AsyncClient) -> CollectorResult:
        jobs_by_slug: dict[str, RawJob] = {}
        errors: list[str] = []

        # Query visa-sponsored feed first so visa_hint=True is preserved cleanly.
        queries: list[tuple[dict[str, str | int], bool | None]] = []
        for page in range(1, self.max_pages + 1):
            queries.append(({"visa_sponsorship": "true", "page": page}, True))
        for page in range(1, 3):
            queries.append(({"page": page}, None))

        for params, visa_flag in queries:
            payload, err = await get_json_safe(client, self.BASE_URL, params=params)
            if err:
                errors.append(err)
                continue
            items = payload.get("data", []) if isinstance(payload, dict) else []
            if not items:
                continue
            for item in items:
                slug = str(item.get("slug") or item.get("url") or "")
                if not slug:
                    continue
                existing = jobs_by_slug.get(slug)
                if existing is not None:
                    if visa_flag is True:
                        existing.visa_hint = True
                    continue
                jobs_by_slug[slug] = RawJob(
                    source=self.name,
                    external_id=slug,
                    title=str(item.get("title") or "").strip(),
                    company=str(item.get("company_name") or "").strip(),
                    location=str(item.get("location") or "").strip(),
                    description=str(item.get("description") or ""),
                    apply_url=str(item.get("url") or "").strip(),
                    source_url=str(item.get("url") or "").strip(),
                    posted_at=epoch_to_iso(item.get("created_at")),
                    remote_hint=bool(item.get("remote")) if "remote" in item else None,
                    visa_hint=visa_flag,
                    employment_type_hint=", ".join(str(jt) for jt in (item.get("job_types") or [])),
                    tags=[str(t) for t in (item.get("tags") or [])],
                )

        err_msg = "; ".join(errors) if (errors and not jobs_by_slug) else None
        return CollectorResult(source=self.name, jobs=list(jobs_by_slug.values()), error=err_msg)
