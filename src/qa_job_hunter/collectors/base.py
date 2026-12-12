"""Base collector interface and shared HTTP helpers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging
from typing import Any

import httpx

from qa_job_hunter.models import RawJob

DEFAULT_HEADERS = {
    "User-Agent": "QAJobHunter/1.0 (+https://github.com/local/qa-job-hunter)",
    "Accept": "application/json, text/html, application/xml;q=0.9, */*;q=0.8",
}

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class CollectorResult:
    """Output and diagnostics from a single collector run."""

    source: str
    jobs: list[RawJob] = field(default_factory=list)
    error: str | None = None


def epoch_to_iso(value: int | float | str | None) -> str:
    """Convert Unix seconds or milliseconds timestamp into an ISO-8601 date string."""
    if value is None or value == "":
        return ""
    try:
        num = float(value)
    except (TypeError, ValueError):
        return str(value)
    if num > 10_000_000_000:
        num /= 1000.0
    if num <= 0:
        return ""
    return datetime.fromtimestamp(num, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def format_salary_range(
    min_sal: Any,
    max_sal: Any,
    currency: str = "",
    period: str = "",
) -> str:
    """Format numeric min/max salary fields into a concise display string."""
    try:
        low = float(min_sal) if min_sal not in (None, "", 0, "0") else None
        high = float(max_sal) if max_sal not in (None, "", 0, "0") else None
    except (TypeError, ValueError):
        return ""
    if low is None and high is None:
        return ""
    curr = f"{currency.strip()} " if currency else ""
    per = f"/{period.strip()}" if period else ""
    if low is not None and high is not None:
        return f"{curr}{int(low):,} - {int(high):,}{per}"
    val = low if low is not None else high
    assert val is not None
    return f"{curr}{int(val):,}{per}"


class BaseCollector(ABC):
    """Abstract base class for all job data collectors."""

    name: str = "base"

    @abstractmethod
    async def collect(self, client: httpx.AsyncClient) -> CollectorResult:
        """Fetch raw job postings asynchronously."""


async def get_json_safe(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 15.0,
) -> tuple[Any | None, str | None]:
    """Perform a GET request expecting JSON, returning (payload, error_message)."""
    try:
        response = await client.get(url, params=params, headers=headers, timeout=timeout)
        if response.status_code == 404:
            return None, "HTTP 404"
        response.raise_for_status()
        return response.json(), None
    except (httpx.HTTPError, ValueError) as exc:
        logger.debug("GET %s failed: %s", url, exc)
        return None, str(exc)
