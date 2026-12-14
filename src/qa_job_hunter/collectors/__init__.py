"""Registry of enabled job collectors."""

from __future__ import annotations

from qa_job_hunter.collectors.arbeitnow import ArbeitnowCollector
from qa_job_hunter.collectors.ats_boards import ATSBoardsCollector
from qa_job_hunter.collectors.base import BaseCollector
from qa_job_hunter.collectors.community_boards import (
    HNHiringCollector,
    LandingJobsCollector,
    WorkingNomadsCollector,
)
from qa_job_hunter.collectors.optional_apis import (
    AdzunaCollector,
    JSearchCollector,
    SerpAPIJobsCollector,
)
from qa_job_hunter.collectors.public_boards import (
    HimalayasCollector,
    JobicyCollector,
    RemoteOKCollector,
    RemotiveCollector,
)
from qa_job_hunter.collectors.qajobs_india import QAJobsIndiaCollector
from qa_job_hunter.collectors.rss_feeds import RSSFeedsCollector, TelegramPublicChannelCollector
from qa_job_hunter.config import AppConfig


def build_collectors(config: AppConfig) -> list[BaseCollector]:
    """Build all configured zero-key collectors plus any optional API-key collectors."""
    collectors: list[BaseCollector] = [
        ArbeitnowCollector(),
        RemotiveCollector(),
        JobicyCollector(),
        RemoteOKCollector(),
        HimalayasCollector(),
        HNHiringCollector(),
        WorkingNomadsCollector(),
        LandingJobsCollector(),
        QAJobsIndiaCollector(),
        ATSBoardsCollector(
            greenhouse_boards=config.greenhouse_boards,
            lever_boards=config.lever_boards,
            ashby_boards=config.ashby_boards,
            workable_boards=config.workable_boards,
            smartrecruiters_boards=config.smartrecruiters_boards,
            recruitee_boards=config.recruitee_boards,
        ),
        RSSFeedsCollector(config.rss_feeds),
    ]

    if config.public_telegram_channels:
        collectors.append(TelegramPublicChannelCollector(config.public_telegram_channels))

    if config.adzuna_app_id and config.adzuna_app_key:
        collectors.append(
            AdzunaCollector(
                config.adzuna_app_id,
                config.adzuna_app_key,
                config.adzuna_countries,
            )
        )

    if config.rapidapi_jsearch_key:
        collectors.append(JSearchCollector(config.rapidapi_jsearch_key, config.search_queries))

    if config.serpapi_key:
        collectors.append(SerpAPIJobsCollector(config.serpapi_key, config.search_queries))

    return collectors
