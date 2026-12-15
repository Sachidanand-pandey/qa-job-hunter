"""Configuration loader combining environment variables and config/sources.json."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta, timezone, tzinfo
import json
import os
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv

from qa_job_hunter.pitch_builder import CandidateProfile, load_candidate_profile


def resolve_timezone(tz_name: str) -> tzinfo:
    """Resolve an IANA timezone name with a safe Windows fallback when tzdata is absent."""
    cleaned = (tz_name or "Asia/Kolkata").strip()
    try:
        return ZoneInfo(cleaned)
    except ZoneInfoNotFoundError:
        upper = cleaned.upper()
        if upper in {"ASIA/KOLKATA", "ASIA/CALCUTTA", "IST"}:
            return timezone(timedelta(hours=5, minutes=30), name="IST")
        if upper == "UTC":
            return timezone.utc
        return timezone.utc


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on", "y"}


def _parse_int(value: str | None, default: int) -> int:
    if value is None or value.strip() == "":
        return default
    try:
        return int(value.strip())
    except ValueError:
        return default


def _parse_csv_list(value: str | None, default: list[str]) -> list[str]:
    if not value or not value.strip():
        return list(default)
    return [item.strip() for item in value.split(",") if item.strip()]


def _normalize_hhmm(value: str | None, default: str = "05:40") -> str:
    """Normalize 'H:MM' or 'HH:MM' into zero-padded 'HH:MM' 24-hour format."""
    raw = (value or "").strip()
    if not raw or ":" not in raw:
        return default
    parts = raw.split(":", 1)
    try:
        hour, minute = int(parts[0]), int(parts[1])
    except ValueError:
        return default
    if 0 <= hour <= 23 and 0 <= minute <= 59:
        return f"{hour:02d}:{minute:02d}"
    return default


@dataclass(slots=True)
class RSSFeedConfig:
    """Single RSS/Atom job feed entry."""

    name: str
    url: str
    default_work_mode: str = "Remote"


@dataclass(slots=True)
class AppConfig:
    """Runtime settings for collectors, filtering, reporting, and Telegram."""

    project_root: Path
    data_dir: Path
    reports_dir: Path
    db_path: Path

    telegram_bot_token: str = ""
    telegram_chat_ids: list[str] = field(default_factory=list)

    min_experience_years: int = 3
    max_experience_years: int = 5
    include_unspecified_experience: bool = True
    max_job_age_days: int = 14
    spoken_languages: list[str] = field(default_factory=lambda: ["english", "hindi"])

    daily_run_time: str = "05:40"
    timezone: str = "Asia/Kolkata"

    enrich_job_page_contacts: bool = True
    max_contact_enrich_pages: int = 80

    max_jobs_per_category_in_message: int = 15
    send_excel_in_telegram: bool = False
    send_csv_in_telegram: bool = False

    adzuna_app_id: str = ""
    adzuna_app_key: str = ""
    adzuna_countries: list[str] = field(default_factory=lambda: ["in", "gb", "de", "nl", "sg"])

    rapidapi_jsearch_key: str = ""
    serpapi_key: str = ""

    greenhouse_boards: list[str] = field(default_factory=list)
    lever_boards: list[str] = field(default_factory=list)
    ashby_boards: list[str] = field(default_factory=list)
    workable_boards: list[str] = field(default_factory=list)
    smartrecruiters_boards: list[str] = field(default_factory=list)
    recruitee_boards: list[str] = field(default_factory=list)
    rss_feeds: list[RSSFeedConfig] = field(default_factory=list)
    public_telegram_channels: list[str] = field(default_factory=list)
    search_queries: dict[str, list[str]] = field(default_factory=dict)
    candidate_profile: CandidateProfile = field(default_factory=CandidateProfile)

    @property
    def telegram_configured(self) -> bool:
        """Return True when bot token and at least one chat ID are set."""
        return bool(self.telegram_bot_token and self.telegram_chat_ids)


def load_config(project_root: Path | None = None, env_file: Path | None = None) -> AppConfig:
    """Load configuration from .env and config/sources.json."""
    root = project_root or Path(__file__).resolve().parents[2]
    resolved_env = env_file or (root / ".env")
    if resolved_env.exists():
        load_dotenv(resolved_env, override=False)

    sources_path = root / "config" / "sources.json"
    sources_data: dict[str, Any] = {}
    if sources_path.exists():
        sources_data = json.loads(sources_path.read_text(encoding="utf-8"))

    data_dir = root / "data"
    reports_dir = root / "reports"
    data_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)

    rss_feeds = [
        RSSFeedConfig(
            name=item.get("name", "RSS Feed"),
            url=item["url"],
            default_work_mode=item.get("default_work_mode", "Remote"),
        )
        for item in sources_data.get("rss_feeds", [])
        if item.get("url")
    ]

    profile_env = os.getenv("CANDIDATE_PROFILE_PATH", "").strip()
    profile_path = Path(profile_env) if profile_env else (root / "config" / "candidate_profile.json")

    return AppConfig(
        project_root=root,
        data_dir=data_dir,
        reports_dir=reports_dir,
        db_path=data_dir / "jobs.db",
        telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
        telegram_chat_ids=_parse_csv_list(os.getenv("TELEGRAM_CHAT_ID"), []),
        min_experience_years=_parse_int(os.getenv("MIN_EXPERIENCE_YEARS"), 3),
        max_experience_years=_parse_int(os.getenv("MAX_EXPERIENCE_YEARS"), 5),
        include_unspecified_experience=_parse_bool(
            os.getenv("INCLUDE_UNSPECIFIED_EXPERIENCE"), True
        ),
        max_job_age_days=_parse_int(os.getenv("MAX_JOB_AGE_DAYS"), 14),
        spoken_languages=[
            lang.lower()
            for lang in _parse_csv_list(os.getenv("SPOKEN_LANGUAGES"), ["english", "hindi"])
        ],
        daily_run_time=_normalize_hhmm(os.getenv("DAILY_RUN_TIME"), "05:40"),
        timezone=os.getenv("TIMEZONE", "Asia/Kolkata").strip() or "Asia/Kolkata",
        enrich_job_page_contacts=_parse_bool(
            os.getenv("ENRICH_JOB_PAGE_CONTACTS"), True
        ),
        max_contact_enrich_pages=_parse_int(
            os.getenv("MAX_CONTACT_ENRICH_PAGES"), 80
        ),
        max_jobs_per_category_in_message=_parse_int(
            os.getenv("MAX_JOBS_PER_CATEGORY_IN_MESSAGE"), 15
        ),
        send_excel_in_telegram=_parse_bool(
            os.getenv("SEND_EXCEL_IN_TELEGRAM"), False
        ),
        send_csv_in_telegram=_parse_bool(
            os.getenv("SEND_CSV_IN_TELEGRAM"), False
        ),
        adzuna_app_id=os.getenv("ADZUNA_APP_ID", "").strip(),
        adzuna_app_key=os.getenv("ADZUNA_APP_KEY", "").strip(),
        adzuna_countries=_parse_csv_list(
            os.getenv("ADZUNA_COUNTRIES"), ["in", "gb", "de", "nl", "sg"]
        ),
        rapidapi_jsearch_key=os.getenv("RAPIDAPI_JSEARCH_KEY", "").strip(),
        serpapi_key=os.getenv("SERPAPI_KEY", "").strip(),
        greenhouse_boards=list(sources_data.get("greenhouse_boards", [])),
        lever_boards=list(sources_data.get("lever_boards", [])),
        ashby_boards=list(sources_data.get("ashby_boards", [])),
        workable_boards=list(sources_data.get("workable_boards", [])),
        smartrecruiters_boards=list(sources_data.get("smartrecruiters_boards", [])),
        recruitee_boards=list(sources_data.get("recruitee_boards", [])),
        rss_feeds=rss_feeds,
        public_telegram_channels=list(sources_data.get("public_telegram_channels", [])),
        search_queries=dict(sources_data.get("search_queries", {})),
        candidate_profile=load_candidate_profile(profile_path),
    )
