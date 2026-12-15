"""End-to-end collection, filtering, contact enrichment, storage, and Telegram dispatch."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime
import logging
from pathlib import Path

import httpx

from qa_job_hunter.collectors import build_collectors
from qa_job_hunter.collectors.base import DEFAULT_HEADERS, CollectorResult
from qa_job_hunter.config import AppConfig, resolve_timezone
from qa_job_hunter.contact_extractor import (
    company_origin_from_emails,
    discover_ats_job_url,
    discover_company_origin_by_name,
    extract_company_origin,
    extract_contacts_from_text,
    extract_direct_apply_url,
    extract_matching_job_url,
    fetch_company_recruiting_contacts,
    fetch_page_contacts,
    is_company_apply_url,
    is_job_portal_url,
    resolve_portal_apply_redirect,
    select_company_apply_url,
)
from qa_job_hunter.filters import evaluate_raw_job, matches_cities
from qa_job_hunter.models import (
    ContactInfo,
    JobCategory,
    JobListing,
    _normalize_token,
    build_dedup_key,
    is_generic_company,
    normalize_city_token,
    normalize_exp_token,
    normalize_role_core,
)
from qa_job_hunter.reports import (
    export_csv_report,
    export_excel_report,
    format_telegram_payloads,
)
from qa_job_hunter.storage import JobStorage
from qa_job_hunter.telegram_client import TelegramBotClient, TelegramMessage

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class PipelineResult:
    """Summary and generated file artifacts from a full job-hunting run."""

    total_raw_fetched: int
    matched_jobs: list[JobListing]
    new_jobs: list[JobListing]
    report_jobs: list[JobListing]
    excel_path: Path | None = None
    csv_path: Path | None = None
    telegram_messages: list[str] = field(default_factory=list)
    telegram_payloads: list[TelegramMessage] = field(default_factory=list)
    telegram_sent: bool = False
    collector_errors: list[str] = field(default_factory=list)


def _compute_score(
    exp_bonus: int,
    category: JobCategory,
    visa_sponsored: bool,
    has_contacts: bool,
    skills: list[str],
) -> int:
    score = exp_bonus + min(len(skills) * 4, 20)
    if visa_sponsored:
        score += 15
    if category == JobCategory.VISA_ONSITE:
        score += 10
    if category == JobCategory.FREELANCE:
        score += 12
    if has_contacts:
        score += 25
    return score


async def _enrich_missing_contacts(
    client: httpx.AsyncClient,
    listings: list[JobListing],
    max_pages: int,
) -> None:
    targets = [
        j
        for j in listings
        if (not j.has_hr_contact or not select_company_apply_url(j.apply_url))
        and (
            j.apply_url
            or j.source_url
            or not is_generic_company(j.company)
            or bool(company_origin_from_emails(j.hr_emails))
        )
    ][:max_pages]
    if not targets:
        return
    semaphore = asyncio.Semaphore(5)
    company_cache: dict[str, tuple[ContactInfo, list[tuple[str, str]]]] = {}
    cache_locks: dict[str, asyncio.Lock] = {}
    name_origin_cache: dict[str, str | None] = {}
    name_locks: dict[str, asyncio.Lock] = {}
    ats_job_cache: dict[tuple[str, str], str | None] = {}

    async def enrich_one(job: JobListing) -> None:
        had_contact = job.has_hr_contact
        url = job.apply_url or job.source_url
        if not select_company_apply_url(job.apply_url):
            desc_direct = extract_direct_apply_url(job.description, job.source_url, job.company)
            if desc_direct and is_company_apply_url(desc_direct):
                job.apply_url = desc_direct
                url = desc_direct

        raw_html = ""
        page_info = ContactInfo()
        is_shared_portal_page = is_job_portal_url(url) and (
            job.has_hr_contact
            or "/daily-qa-jobs/" in (url or "").lower()
            or "t.me/s/" in (url or "").lower()
        )
        if url and not is_shared_portal_page:
            async with semaphore:
                page_info, raw_html = await fetch_page_contacts(client, url)

        if is_job_portal_url(job.apply_url or url) and not is_shared_portal_page:
            direct_url = extract_direct_apply_url(raw_html, url, job.company)
            if not direct_url:
                async with semaphore:
                    redir_url, redir_info, redir_html = await resolve_portal_apply_redirect(client, raw_html, url)
                if redir_url and is_company_apply_url(redir_url):
                    direct_url = redir_url
                    page_info.merge(redir_info)
                    if redir_html:
                        raw_html = redir_html
            if direct_url and is_company_apply_url(direct_url):
                job.apply_url = direct_url
                if not page_info.has_direct_contact and direct_url != url:
                    async with semaphore:
                        direct_info, direct_html = await fetch_page_contacts(client, direct_url)
                    page_info.merge(direct_info)
                    if direct_html:
                        raw_html = direct_html

        if not page_info.has_direct_contact or not select_company_apply_url(job.apply_url):
            origin = extract_company_origin(raw_html or job.description, job.apply_url or url, job.company)
            if not origin:
                origin = company_origin_from_emails([*job.hr_emails, *page_info.emails])
            if not origin and not is_generic_company(job.company):
                comp_key = _normalize_token(job.company)
                if comp_key:
                    nlock = name_locks.setdefault(comp_key, asyncio.Lock())
                    async with nlock:
                        if comp_key not in name_origin_cache:
                            async with semaphore:
                                name_origin_cache[comp_key] = await discover_company_origin_by_name(
                                    client, job.company
                                )
                        origin = name_origin_cache[comp_key]
            if origin:
                lock = cache_locks.setdefault(origin, asyncio.Lock())
                async with lock:
                    if origin not in company_cache:
                        pages_out: list[tuple[str, str]] = []
                        async with semaphore:
                            base_info = await fetch_company_recruiting_contacts(
                                client,
                                origin,
                                company_name=job.company,
                                careers_pages_out=pages_out,
                            )
                        company_cache[origin] = (base_info, pages_out)
                cached_info, cached_pages = company_cache[origin]
                page_info.merge(cached_info)
                # Match the current job's specific title against cached company careers HTML cleanly per job.
                if job.title and cached_pages:
                    for c_url, c_html in cached_pages:
                        specific_url = extract_matching_job_url(c_html, c_url, job.title)
                        if specific_url and is_company_apply_url(specific_url):
                            page_info.company_apply_url = specific_url
                            if not page_info.has_direct_contact and specific_url.rstrip("/") != c_url.rstrip("/"):
                                async with semaphore:
                                    sp_info, _ = await fetch_page_contacts(client, specific_url)
                                page_info.merge(sp_info)
                            break

        if (
            not select_company_apply_url(job.apply_url)
            and not page_info.company_apply_url
            and not is_generic_company(job.company)
        ):
            ats_key = (_normalize_token(job.company), normalize_role_core(job.title, job.company))
            if ats_key not in ats_job_cache:
                async with semaphore:
                    ats_job_cache[ats_key] = await discover_ats_job_url(client, job.company, job.title)
            if ats_job_cache[ats_key]:
                page_info.company_apply_url = ats_job_cache[ats_key]

        if (
            not select_company_apply_url(job.apply_url)
            and page_info.company_apply_url
            and is_company_apply_url(page_info.company_apply_url)
        ):
            job.apply_url = page_info.company_apply_url

        if is_job_portal_url(job.apply_url) or not is_company_apply_url(job.apply_url):
            job.apply_url = ""

        if page_info.emails:
            for email in page_info.emails:
                if email not in job.hr_emails:
                    job.hr_emails.append(email)
        if page_info.phones:
            for phone in page_info.phones:
                if phone not in job.hr_phones:
                    job.hr_phones.append(phone)
        if not job.hr_name and page_info.recruiter_name:
            job.hr_name = page_info.recruiter_name
        if not had_contact and job.has_hr_contact:
            job.score += 25

    await asyncio.gather(*(enrich_one(j) for j in targets), return_exceptions=True)


def _deduplicate_listings(listings: list[JobListing]) -> list[JobListing]:
    """Deduplicate cross-source and anonymized re-posts, keeping named/contact-rich entries."""
    ordered = sorted(
        listings,
        key=lambda j: (
            1 if j.has_hr_contact else 0,
            0 if is_generic_company(j.company) else 1,
            j.score,
        ),
        reverse=True,
    )
    kept: list[JobListing] = []
    by_key: dict[str, JobListing] = {}
    by_url_role: dict[tuple[str, str], JobListing] = {}
    by_comp_role: dict[tuple[str, str], JobListing] = {}
    by_anon_sig: dict[tuple[str, str, str], JobListing] = {}

    for job in ordered:
        role_core = normalize_role_core(job.title, job.company)
        comp_norm = _normalize_token(job.company)
        city_tok = normalize_city_token(job.location)
        exp_tok = normalize_exp_token(job.experience_text)
        url_norm = (job.apply_url or job.source_url or "").strip().lower().rstrip("/")

        existing = by_key.get(job.dedup_key)
        if existing is None and url_norm and role_core:
            existing = by_url_role.get((url_norm, role_core))
        if existing is None and comp_norm and not is_generic_company(job.company) and role_core:
            existing = by_comp_role.get((comp_norm, role_core))
        if existing is None and role_core and city_tok and exp_tok:
            cand = by_anon_sig.get((role_core, city_tok, exp_tok))
            if cand is not None and (
                is_generic_company(job.company) or is_generic_company(cand.company)
            ):
                existing = cand

        if existing is not None:
            for mail in job.hr_emails:
                if mail not in existing.hr_emails:
                    existing.hr_emails.append(mail)
            for phone in job.hr_phones:
                if phone not in existing.hr_phones:
                    existing.hr_phones.append(phone)
            if not existing.hr_name and job.hr_name:
                existing.hr_name = job.hr_name
            if not select_company_apply_url(existing.apply_url) and select_company_apply_url(job.apply_url):
                existing.apply_url = job.apply_url
                if existing.source.startswith("QAJobsIndia"):
                    existing.source = job.source
            continue

        kept.append(job)
        by_key[job.dedup_key] = job
        if url_norm and role_core:
            by_url_role.setdefault((url_norm, role_core), job)
        if comp_norm and not is_generic_company(job.company) and role_core:
            by_comp_role.setdefault((comp_norm, role_core), job)
        if role_core and city_tok and exp_tok:
            by_anon_sig.setdefault((role_core, city_tok, exp_tok), job)

    return sorted(kept, key=lambda j: j.score, reverse=True)


async def run_pipeline(
    config: AppConfig,
    *,
    send_telegram: bool = True,
    include_seen_in_report: bool = False,
    enrich_contacts: bool | None = None,
    dry_run: bool = False,
    city_filters: list[str] | tuple[str, ...] | None = None,
    export_reports: bool = False,
) -> PipelineResult:
    """Run all collectors, filter QA roles by target years, save to SQLite, and dispatch reports."""
    collectors = build_collectors(config)
    should_enrich = config.enrich_job_page_contacts if enrich_contacts is None else enrich_contacts

    async with httpx.AsyncClient(headers=DEFAULT_HEADERS, follow_redirects=True) as client:
        raw_results = await asyncio.gather(
            *(c.collect(client) for c in collectors),
            return_exceptions=True,
        )

        total_raw = 0
        errors: list[str] = []
        raw_matched: list[JobListing] = []

        for collector, res in zip(collectors, raw_results):
            if isinstance(res, BaseException):
                msg = f"{collector.name}: {res}"
                logger.warning("Collector failed: %s", msg)
                errors.append(msg)
                continue
            assert isinstance(res, CollectorResult)
            if res.error:
                errors.append(f"{res.source}: {res.error}")
            total_raw += len(res.jobs)

            for raw in res.jobs:
                matched, exp, loc, skills, desc_text = evaluate_raw_job(
                    raw,
                    min_exp=config.min_experience_years,
                    max_exp=config.max_experience_years,
                    include_unspecified_exp=config.include_unspecified_experience,
                    spoken_languages=config.spoken_languages,
                    max_age_days=config.max_job_age_days,
                )
                if not matched:
                    continue

                contacts = extract_contacts_from_text(
                    raw.description,
                    seed_emails=raw.raw_emails,
                    seed_phones=raw.raw_phones,
                )
                key = build_dedup_key(raw.company, raw.title, raw.location, raw.apply_url or raw.source_url)
                score = _compute_score(
                    exp.score_bonus,
                    loc.category,
                    loc.visa_sponsored,
                    contacts.has_direct_contact,
                    skills,
                )

                raw_direct = extract_direct_apply_url(raw.description, raw.source_url or raw.apply_url, raw.company)
                raw_apply = raw_direct or raw.apply_url or raw.source_url
                if is_job_portal_url(raw_apply):
                    raw_apply = ""

                listing = JobListing(
                    dedup_key=key,
                    source=raw.source,
                    external_id=raw.external_id,
                    title=raw.title,
                    company=raw.company,
                    location=raw.location or loc.country,
                    country=loc.country,
                    category=loc.category,
                    work_mode=loc.work_mode,
                    employment_type=loc.employment_type,
                    is_freelance=loc.is_freelance,
                    visa_sponsored=loc.visa_sponsored,
                    experience_text=exp.experience_text,
                    min_exp_years=exp.min_years,
                    max_exp_years=exp.max_years,
                    experience_match=exp.match_label,
                    skills=skills,
                    salary=raw.salary,
                    posted_at=raw.posted_at,
                    apply_url=raw_apply,
                    source_url=raw.source_url or raw.apply_url,
                    description=desc_text,
                    hr_emails=contacts.emails,
                    hr_phones=contacts.phones,
                    hr_name=contacts.recruiter_name or "",
                    score=score,
                )
                raw_matched.append(listing)

        matched_list = _deduplicate_listings(raw_matched)

        if should_enrich and matched_list and not dry_run:
            await _enrich_missing_contacts(client, matched_list, config.max_contact_enrich_pages)
            matched_list.sort(key=lambda j: j.score, reverse=True)

        storage = JobStorage(config.db_path)
        if dry_run:
            new_jobs = matched_list
        else:
            new_jobs, _ = storage.upsert_jobs(matched_list)
            storage.record_run(total_raw, len(matched_list), new_jobs, errors)

        report_jobs = matched_list if include_seen_in_report else new_jobs
        report_jobs = [
            j
            for j in report_jobs
            if j.has_hr_contact or bool(select_company_apply_url(j.apply_url, j.source_url))
        ]
        if city_filters:
            report_jobs = [
                j for j in report_jobs if matches_cities(j.location, j.title, city_filters)
            ]
        tz = resolve_timezone(config.timezone)
        stamp = datetime.now(tz=tz).strftime("%Y-%m-%d_%H%M")
        generated_str = datetime.now(tz=tz).strftime("%Y-%m-%d %H:%M %Z")

        exp_window = f"{config.min_experience_years}-{config.max_experience_years}"
        excel_path: Path | None = None
        csv_path: Path | None = None
        if config.send_excel_in_telegram or export_reports:
            excel_path = config.reports_dir / f"qa_automation_jobs_{stamp}.xlsx"
            export_excel_report(
                report_jobs,
                excel_path,
                generated_at=generated_str,
                total_raw_fetched=total_raw,
                exp_window=exp_window,
            )
        if config.send_csv_in_telegram or export_reports:
            csv_path = config.reports_dir / f"qa_automation_jobs_{stamp}.csv"
            export_csv_report(report_jobs, csv_path)

        heading = (
            f"Daily QA Automation Job Report ({exp_window} Years)"
            if new_jobs
            else f"QA Automation Report ({exp_window} Years | Active Matches)"
        )
        tg_payloads = format_telegram_payloads(
            report_jobs,
            profile=config.candidate_profile,
            total_raw_fetched=total_raw,
            new_only_count=len(new_jobs),
            timezone_name=config.timezone,
            max_per_category=config.max_jobs_per_category_in_message,
            heading=heading,
            exp_window=exp_window,
            include_excel_note=config.send_excel_in_telegram,
        )
        tg_messages = [p.text for p in tg_payloads]

        telegram_sent = False
        if send_telegram and not dry_run and config.telegram_configured and report_jobs:
            tg = TelegramBotClient(config.telegram_bot_token)
            for chat_id in config.telegram_chat_ids:
                await tg.send_payloads(client, chat_id, tg_payloads)
                if config.send_excel_in_telegram and excel_path is not None:
                    await tg.send_document(
                        client,
                        chat_id,
                        excel_path,
                        caption=f"📊 Full QA Automation Report ({len(report_jobs)} jobs | {len(new_jobs)} new)",
                    )
                if config.send_csv_in_telegram and csv_path is not None:
                    await tg.send_document(
                        client,
                        chat_id,
                        csv_path,
                        caption=f"📄 CSV Export — QA Automation Jobs ({exp_window} yrs)",
                    )
            telegram_sent = True

    return PipelineResult(
        total_raw_fetched=total_raw,
        matched_jobs=matched_list,
        new_jobs=new_jobs,
        report_jobs=report_jobs,
        excel_path=excel_path,
        csv_path=csv_path,
        telegram_messages=tg_messages,
        telegram_payloads=tg_payloads,
        telegram_sent=telegram_sent,
        collector_errors=errors,
    )
