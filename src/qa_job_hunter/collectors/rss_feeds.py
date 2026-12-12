"""Free RSS/Atom feed and public Telegram channel web preview collectors."""

from __future__ import annotations

import re

from bs4 import BeautifulSoup
import feedparser
import httpx

from qa_job_hunter.collectors.base import BaseCollector, CollectorResult
from qa_job_hunter.config import RSSFeedConfig
from qa_job_hunter.models import RawJob


def _split_rss_title(raw_title: str) -> tuple[str, str]:
    """Split 'Company: Job Title' or 'Job Title at Company' patterns cleanly."""
    clean = re.sub(r"\s+", " ", raw_title or "").strip()
    if ": " in clean:
        left, right = clean.split(": ", 1)
        if len(left) <= 45 and right:
            return left.strip(), right.strip()
    if " at " in clean:
        left, right = clean.rsplit(" at ", 1)
        if len(right) <= 45 and left:
            return right.strip(), left.strip()
    return "Company (See Post)", clean


class RSSFeedsCollector(BaseCollector):
    """Collect jobs from configured public RSS/Atom job feeds."""

    name = "RSS-Feeds"

    def __init__(self, feeds: list[RSSFeedConfig]) -> None:
        self.feeds = feeds

    async def collect(self, client: httpx.AsyncClient) -> CollectorResult:
        jobs_by_url: dict[str, RawJob] = {}
        errors: list[str] = []

        for feed_cfg in self.feeds:
            try:
                response = await client.get(feed_cfg.url, timeout=15.0, follow_redirects=True)
                response.raise_for_status()
            except httpx.HTTPError as exc:
                errors.append(f"{feed_cfg.name}: {exc}")
                continue

            parsed = feedparser.parse(response.text)
            for entry in parsed.get("entries", []):
                link = str(entry.get("link") or "").strip()
                if not link or link in jobs_by_url:
                    continue
                company, title = _split_rss_title(str(entry.get("title") or ""))
                summary = str(entry.get("summary") or entry.get("description") or "")
                location = str(entry.get("location") or entry.get("region") or feed_cfg.default_work_mode)
                jobs_by_url[link] = RawJob(
                    source=f"RSS:{feed_cfg.name}",
                    external_id=str(entry.get("id") or link),
                    title=title,
                    company=company,
                    location=location,
                    description=summary,
                    apply_url=link,
                    source_url=link,
                    posted_at=str(entry.get("published") or entry.get("updated") or ""),
                    remote_hint=True if feed_cfg.default_work_mode.lower() == "remote" else None,
                    work_mode_hint=feed_cfg.default_work_mode,
                    tags=[str(t.get("term") or "") for t in (entry.get("tags") or []) if isinstance(t, dict)],
                )

        err = "; ".join(errors) if (errors and not jobs_by_url) else None
        return CollectorResult(source=self.name, jobs=list(jobs_by_url.values()), error=err)


class TelegramPublicChannelCollector(BaseCollector):
    """Parse public Telegram job channels (t.me/s/<channel>) configured by the user."""

    name = "Telegram-Public-Channels"

    def __init__(self, channels: list[str]) -> None:
        self.channels = [ch.lstrip("@").strip() for ch in channels if ch.strip()]

    async def collect(self, client: httpx.AsyncClient) -> CollectorResult:
        if not self.channels:
            return CollectorResult(source=self.name, jobs=[])

        jobs: list[RawJob] = []
        errors: list[str] = []

        for channel in self.channels:
            url = f"https://t.me/s/{channel}"
            try:
                response = await client.get(url, timeout=15.0, follow_redirects=True)
                response.raise_for_status()
            except httpx.HTTPError as exc:
                errors.append(f"@{channel}: {exc}")
                continue

            soup = BeautifulSoup(response.text, "html.parser")
            for msg in soup.select(".tgme_widget_message_wrap"):
                text_el = msg.select_one(".tgme_widget_message_text")
                if not text_el:
                    continue
                raw_html = str(text_el)
                plain = text_el.get_text("\n", strip=True)
                if len(plain) < 30:
                    continue
                first_line = plain.splitlines()[0][:120]
                link_el = msg.select_one("a.tgme_widget_message_date")
                post_url = str(link_el.get("href") or url) if link_el else url
                time_el = msg.select_one("time")
                posted_at = str(time_el.get("datetime") or "") if time_el else ""

                external_links = [
                    str(a.get("href"))
                    for a in text_el.find_all("a", href=True)
                    if str(a.get("href")).startswith("http") and "t.me/" not in str(a.get("href"))
                ]
                apply_url = external_links[0] if external_links else post_url
                jobs.append(
                    RawJob(
                        source=f"Telegram:@{channel}",
                        external_id=post_url,
                        title=first_line,
                        company="See Telegram Post",
                        location=plain[:300],
                        description=raw_html,
                        apply_url=apply_url,
                        source_url=post_url,
                        posted_at=posted_at,
                    )
                )

        err = "; ".join(errors) if (errors and not jobs) else None
        return CollectorResult(source=self.name, jobs=jobs, error=err)
