"""Personalized Gmail & WhatsApp job-application draft builders from candidate profile."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import re
from typing import Any
from urllib.parse import quote, urlencode

from qa_job_hunter.contact_extractor import select_company_apply_url
from qa_job_hunter.models import JobCategory, JobListing

MAX_GMAIL_URL_LENGTH = 1400
MAX_WHATSAPP_URL_LENGTH = 900


def _strict_quote(
    value: str,
    safe: str = "",
    encoding: str | None = None,
    errors: str | None = None,
) -> str:
    return quote(str(value), safe="")


@dataclass(slots=True)
class CandidateProfile:
    """Candidate resume details used to tailor Gmail and WhatsApp pitches."""

    full_name: str = "Sachidanand Pandey"
    headline: str = "Software Quality Engineer | Automation Test Engineer"
    experience_years: str = "4"
    phone: str = "+91 8808185568"
    email: str = "sachinbst41@gmail.com"
    linkedin: str = "https://www.linkedin.com/in/sachidanand-pandey-2bb2a31b5"
    current_company: str = "Infosys"
    previous_company: str = "Fleek IT Solutions"
    core_skills: list[str] = field(
        default_factory=lambda: [
            "Selenium WebDriver",
            "Java",
            "TestNG",
            "Cypress",
            "JavaScript",
            "Cucumber (BDD)",
            "Page Object Model",
            "SQL / ETL Data Validation",
            "JIRA",
            "Micro Focus ALM",
            "Git / GitLab / GitHub",
        ]
    )
    domains: list[str] = field(
        default_factory=lambda: [
            "Banking (NatWest)",
            "Government / Taxation (Income Tax AO Portal)",
            "Real Estate (Batch Leads)",
            "B2B E-Procurement (Septa / Gloopro)",
        ]
    )
    education: str = "MCA (IGNOU, 2025), BCA (2022)"
    notice_period_or_availability: str = "Immediate Joiner (0 days notice)"


def load_candidate_profile(profile_path: Path) -> CandidateProfile:
    """Load candidate profile JSON if present, falling back to built-in defaults."""
    if not profile_path.exists():
        return CandidateProfile()
    data: dict[str, Any] = json.loads(profile_path.read_text(encoding="utf-8"))
    defaults = CandidateProfile()
    return CandidateProfile(
        full_name=str(data.get("full_name") or defaults.full_name),
        headline=str(data.get("headline") or defaults.headline),
        experience_years=str(data.get("experience_years") or defaults.experience_years),
        phone=str(data.get("phone") or defaults.phone),
        email=str(data.get("email") or defaults.email),
        linkedin=str(data.get("linkedin") or defaults.linkedin),
        current_company=str(data.get("current_company") or defaults.current_company),
        previous_company=str(data.get("previous_company") or defaults.previous_company),
        core_skills=list(data.get("core_skills") or defaults.core_skills),
        domains=list(data.get("domains") or defaults.domains),
        education=str(data.get("education") or defaults.education),
        notice_period_or_availability=str(
            data.get("notice_period_or_availability") or defaults.notice_period_or_availability
        ),
    )


def _matching_resume_highlights(job: JobListing, profile: CandidateProfile) -> list[str]:
    """Select relevant technical QA skills from the resume without duplicating static tools."""
    job_text = f"{job.title} {' '.join(job.skills)} {job.description[:800]}".lower()
    # Static trailing tools are added once at the end of Core Skills, so exclude them from dynamic picks.
    static_tools = {"jira", "micro focus alm", "git / gitlab / github"}
    matched: list[str] = []
    for skill in profile.core_skills:
        if skill.lower() in static_tools:
            continue
        base_token = skill.split("(")[0].split("/")[0].strip().lower()
        if base_token and base_token in job_text:
            matched.append(skill)
    if not matched:
        matched = ["Selenium WebDriver", "Java", "TestNG", "Cypress", "Cucumber (BDD)"]
    else:
        for fallback in ("Selenium WebDriver", "Java", "Cypress", "TestNG", "Cucumber (BDD)"):
            if fallback not in matched and len(matched) < 5:
                matched.append(fallback)
    return matched[:5]


def _pick_short_project_fit(job: JobListing) -> str:
    """Pick a concise 1-line resume project highlight matching the job's domain/stack."""
    # Focus on title, company, skills, and opening description to avoid bottom industry boilerplate.
    blob = f"{job.title} {job.company} {' '.join(job.skills)} {job.description[:600]}".lower()

    if any(k in blob for k in ("manual", "functional", "exploratory", "uat", "smoke", "sanity")) and not any(
        k in blob for k in ("selenium", "cypress", "playwright", "sdet", "automation")
    ):
        return (
            "Owned manual, functional, regression, UAT & SQL/ETL QA across Infosys (AO Portal & NatWest) "
            "and Fleek IT (Batch Leads & Septa)."
        )
    if any(k in blob for k in ("bank", "fintech", "payment", "banking", "insurance", "trading")):
        return (
            "Automated retail & corporate banking payments on Infosys NatWest using Selenium WebDriver, "
            "Java, Cucumber (BDD) & GitLab."
        )
    if any(k in blob for k in ("cypress", "javascript", "typescript", "playwright", "ecommerce", "e-commerce", "b2b", "procurement", "frontend")):
        return (
            "Automated B2B e-procurement regression suites on Septa using Cypress (JS) custom commands "
            "alongside Selenium/Java at Infosys."
        )
    if any(k in blob for k in ("etl", "sql", "data validation", "analytics", "database", "warehouse", "bi", "reporting")):
        return (
            "Led Selenium (Java) & SQL/ETL data validation (counts, mapping, null/duplicate checks) "
            "on Batch Leads US Real Estate at Fleek IT."
        )
    if any(k in blob for k in ("tax", "government", "compliance", "privacy", "governance", "testng", "alm", "enterprise")):
        return (
            "Built Selenium WebDriver, Java & TestNG suites for high-volume compliance workflows on "
            "Infosys AO Portal with Micro Focus ALM."
        )
    return (
        "Delivered Selenium (Java, TestNG, Cucumber BDD) & Cypress (JS) automation plus manual/SQL QA "
        "at Infosys & Fleek IT."
    )


def _short_availability_note(job: JobListing) -> str:
    if job.is_freelance or job.category == JobCategory.FREELANCE:
        return "Immediate Joiner for freelance/contract engagements."
    if job.visa_sponsored or job.category == JobCategory.VISA_ONSITE:
        return f"Immediate Joiner, open to relocating onsite to {job.country or 'your location'} with visa sponsorship."
    if job.category == JobCategory.REMOTE:
        return "Immediate Joiner, experienced with remote Agile teams."
    return f"Immediate Joiner for {job.location or 'India'} opportunities."


def build_email_content(job: JobListing, profile: CandidateProfile) -> tuple[str, str]:
    """Create a well-spaced, concise 6-section application email grounded in the candidate's resume."""
    company = (job.company or "your team").strip()
    greeting = f"Dear {job.hr_name}," if job.hr_name else "Dear Hiring Team,"
    project_fit = _pick_short_project_fit(job)
    skills_str = ", ".join(_matching_resume_highlights(job, profile))
    avail_note = _short_availability_note(job)
    short_linkedin = profile.linkedin.replace("https://www.", "").replace("https://", "")

    if job.is_freelance or job.category == JobCategory.FREELANCE:
        subject = f"Immediate Joiner | Freelance QA: {job.title} - {profile.full_name} ({profile.experience_years} Yrs)"
    elif job.visa_sponsored or job.category == JobCategory.VISA_ONSITE:
        subject = f"Immediate Joiner | {job.title} ({job.country or 'Visa'}) - {profile.full_name} ({profile.experience_years} Yrs QA)"
    else:
        subject = f"Immediate Joiner | {job.title} at {company} - {profile.full_name} ({profile.experience_years} Yrs QA)"

    body_lines = [
        greeting,
        "",
        (
            f"I am applying for the {job.title} role at {company}"
            f"{f' ({job.location})' if job.location else ''}. "
            f"I am an Immediate Joiner with {profile.experience_years} years of QA Automation & Manual Testing "
            f"experience at {profile.current_company} and {profile.previous_company}."
        ),
        "",
        f"• Project Fit: {project_fit}",
        f"• Core Skills: {skills_str}, Manual/Regression, SQL/ETL, JIRA, Micro Focus ALM, GitLab.",
        f"• Availability: {avail_note} Please find my resume attached.",
        "",
        "Best regards,",
        profile.full_name,
        f"Mobile: {profile.phone} | Email: {profile.email}",
        f"LinkedIn: {short_linkedin}",
    ]
    return subject, "\n".join(body_lines)


def build_gmail_compose_url(
    job: JobListing,
    profile: CandidateProfile,
    to_email: str | None = None,
    account_index: int = 0,
) -> str:
    """Build a compact https:// Gmail web-compose URL with To, Subject, and 6-line Body."""
    recipient = (to_email if to_email is not None else (job.hr_emails[0] if job.hr_emails else "")).strip()
    subject, body = build_email_content(job, profile)

    def encode_url(subj: str, msg_body: str) -> str:
        params: dict[str, str] = {"view": "cm", "tf": "1", "fs": "1"}
        if recipient:
            params["to"] = recipient
        params["su"] = subj
        params["body"] = msg_body
        return f"https://mail.google.com/mail/u/{account_index}/?" + urlencode(params, quote_via=_strict_quote)

    url = encode_url(subject, body)
    if len(url) <= MAX_GMAIL_URL_LENGTH:
        return url

    short_subject = f"Immediate Joiner | {job.title[:45]} - {profile.full_name}"
    short_body = (
        f"Dear {job.hr_name or 'Hiring Team'},\n"
        f"Applying for {job.title[:50]} at {job.company or 'your team'} ({profile.experience_years} yrs QA).\n"
        f"{_pick_short_project_fit(job)}\n"
        f"{_short_availability_note(job)} Resume attached.\n"
        f"Regards, {profile.full_name} | {profile.phone} | {profile.email}"
    )
    return encode_url(short_subject, short_body)[:MAX_GMAIL_URL_LENGTH]


def normalize_whatsapp_digits(raw_phone: str) -> str | None:
    """Normalize a phone string into international digits without '+' for wa.me links."""
    cleaned = (raw_phone or "").strip()
    digits = re.sub(r"\D", "", cleaned)
    if not (10 <= len(digits) <= 15):
        return None
    if cleaned.startswith("+"):
        return digits
    if len(digits) == 10 and digits[0] in "6789":
        return f"91{digits}"
    if len(digits) == 11 and digits.startswith("0") and digits[1] in "6789":
        return f"91{digits[1:]}"
    return digits


def build_whatsapp_url(
    job: JobListing,
    profile: CandidateProfile,
    raw_phone: str | None = None,
) -> str | None:
    """Build an https://wa.me/ click-to-chat URL with a tailored message from the resume."""
    phone_val = (raw_phone if raw_phone is not None else (job.hr_phones[0] if job.hr_phones else "")).strip()
    wa_digits = normalize_whatsapp_digits(phone_val)
    if not wa_digits:
        return None

    greeting = f"Hi {job.hr_name}," if job.hr_name else "Hi,"
    company = (job.company or "your company").strip()
    skills_line = ", ".join(_matching_resume_highlights(job, profile)[:4])
    text = (
        f"{greeting} I saw the {job.title} opening at {company} ({job.location or job.work_mode}). "
        f"I have {profile.experience_years} yrs QA experience ({skills_line}) "
        f"at {profile.current_company} & {profile.previous_company} and am an Immediate Joiner. "
        f"May I share my resume? - {profile.full_name} ({profile.email})"
    )
    url = f"https://wa.me/{wa_digits}?text={quote(text, safe='')}"
    if len(url) <= MAX_WHATSAPP_URL_LENGTH:
        return url
    compact = (
        f"{greeting} Interested in {job.title[:60]} at {company[:40]}. "
        f"{profile.experience_years} yrs QA (Selenium, Java, Cypress, TestNG, SQL), Immediate Joiner. "
        f"May I share my resume? - {profile.full_name} ({profile.email})"
    )
    return f"https://wa.me/{wa_digits}?text={quote(compact, safe='')}"


def build_job_inline_keyboard(job: JobListing, profile: CandidateProfile) -> list[list[dict[str, Any]]]:
    """Build Telegram InlineKeyboardButton rows for Gmail, WhatsApp, copy actions, and Apply URL."""
    rows: list[list[dict[str, Any]]] = []

    if job.hr_emails:
        gmail_url = build_gmail_compose_url(job, profile)
        rows.append(
            [
                {"text": "✉️ Send Gmail (Web)", "url": gmail_url},
                {"text": "📋 Copy HR Mail", "copy_text": {"text": job.hr_emails[0][:256]}},
            ]
        )

    if job.hr_phones:
        wa_url = build_whatsapp_url(job, profile)
        phone_row: list[dict[str, Any]] = []
        if wa_url:
            phone_row.append({"text": "💬 Send WhatsApp", "url": wa_url})
        phone_row.append({"text": "📋 Copy HR No", "copy_text": {"text": job.hr_phones[0][:256]}})
        rows.append(phone_row)

    apply_url = select_company_apply_url(job.apply_url, job.source_url)
    if apply_url and " " not in apply_url:
        rows.append([{"text": "🔗 Apply / View Full Job", "url": apply_url}])
    return rows
