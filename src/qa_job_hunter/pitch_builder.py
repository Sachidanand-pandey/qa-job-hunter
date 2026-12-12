"""Personalized Gmail & WhatsApp job-application draft builders from candidate profile."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import re
from typing import Any
from urllib.parse import quote, urlencode

from qa_job_hunter.models import JobCategory, JobListing

MAX_GMAIL_URL_LENGTH = 950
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
    notice_period_or_availability: str = "Immediate Joiner (available to join immediately)"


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
    """Select relevant skills from the candidate's actual resume matching the job."""
    job_text = f"{job.title} {' '.join(job.skills)} {job.description}".lower()
    matched: list[str] = []
    for skill in profile.core_skills:
        base_token = skill.split("(")[0].split("/")[0].strip().lower()
        if base_token and base_token in job_text:
            matched.append(skill)
    if not matched:
        matched = list(profile.core_skills[:5])
    else:
        for fallback in ("Selenium WebDriver", "Java", "Cypress", "Cucumber (BDD)", "TestNG"):
            if fallback not in matched and len(matched) < 5:
                matched.append(fallback)
    return matched[:6]


def _pick_relevant_project_narrative(job: JobListing) -> str:
    """Select the resume project highlight that best aligns with the target job."""
    blob = f"{job.title} {' '.join(job.skills)} {job.description}".lower()

    if any(k in blob for k in ("manual", "functional", "exploratory", "uat", "smoke", "sanity")) and not any(
        k in blob for k in ("selenium", "cypress", "playwright", "sdet", "automation")
    ):
        return (
            "Across Infosys (AO Portal & NatWest) and Fleek IT Solutions (Batch Leads & Septa), "
            "I have owned end-to-end manual and functional QA across SDLC/STLC—test planning, "
            "test case & RTM creation, regression, smoke, sanity, cross-browser, exploratory, and "
            "SQL/ETL validation—while also automating key suites in Selenium and Cypress."
        )
    if any(k in blob for k in ("bank", "fintech", "payment", "finance", "insurance", "trading")):
        return (
            "In my Infosys NatWest banking project, I automated retail and corporate banking payment "
            "flows using Selenium WebDriver, Java, and Cucumber (BDD/Gherkin) with regression suites "
            "maintained in GitLab."
        )
    if any(k in blob for k in ("cypress", "javascript", "typescript", "playwright", "ecommerce", "e-commerce", "b2b", "procurement", "frontend")):
        return (
            "At Fleek IT Solutions (Septa B2B E-Procurement), I automated critical smoke and regression "
            "workflows using Cypress with JavaScript—building reusable custom commands and fixtures—alongside "
            "my Selenium WebDriver & Java framework experience at Infosys."
        )
    if any(k in blob for k in ("etl", "sql", "data validation", "analytics", "database", "warehouse", "bi", "reporting")):
        return (
            "On the US Real Estate Batch Leads platform at Fleek IT Solutions, I combined Selenium WebDriver "
            "(Java) UI automation with SQL/ETL data validation (record counts, mapping, and null/duplicate "
            "checks) for analytics and KPI workflows."
        )
    if any(k in blob for k in ("tax", "government", "compliance", "testng", "alm", "enterprise")):
        return (
            "Most recently at Infosys (Income Tax AO Portal), I built and executed Selenium WebDriver, Java, "
            "and TestNG automation suites for high-volume compliance workflows, tracking defects in Micro Focus ALM."
        )
    return (
        "Across Infosys (AO Portal & NatWest Banking) and Fleek IT Solutions (Batch Leads & Septa B2B), "
        "I have built maintainable automation suites in Selenium WebDriver (Java, TestNG, Cucumber BDD) and "
        "Cypress (JavaScript) while owning regression, smoke, and SQL/ETL validation cycles."
    )


def _job_specific_focus_line(job: JobListing, profile: CandidateProfile) -> str:
    """Create a job-specific technical alignment sentence reflecting the posting's requirements."""
    blob = f"{job.title} {' '.join(job.skills)} {job.description}".lower()
    matched_skills = _matching_resume_highlights(job, profile)
    skills_str = ", ".join(matched_skills)

    extra_notes: list[str] = []
    if "playwright" in blob or "python" in blob:
        extra_notes.append(
            "building on my Cypress/JavaScript and Selenium/Java foundation to adapt quickly to your stack"
        )
    if any(k in blob for k in ("api", "restassured", "postman")):
        extra_notes.append("supporting end-to-end UI, functional, and integration regression coverage")
    if any(k in blob for k in ("ci/cd", "jenkins", "github actions", "gitlab")):
        extra_notes.append("integrating automated regression runs with Git/GitLab CI pipelines")
    if any(k in blob for k in ("ai", "copilot", "llm", "genai")):
        extra_notes.append("leveraging GitHub Copilot, Claude, and ChatGPT to accelerate test design and debugging")

    if extra_notes:
        return f"My core stack covers {skills_str}, while {'; '.join(extra_notes[:2])}."
    return f"My core stack covers {skills_str}, plus Page Object Model, JIRA, Micro Focus ALM, and Git/GitLab."


def _role_context_sentence(job: JobListing, profile: CandidateProfile) -> str:
    availability = profile.notice_period_or_availability.strip() or "Immediate Joiner"
    if job.is_freelance or job.category == JobCategory.FREELANCE:
        return (
            f"I am an {availability} and can start on freelance/contract engagements right away."
            if not availability.lower().startswith("immediate")
            else f"I am an {availability} and can contribute immediately to your QA roadmap."
        )
    if job.visa_sponsored or job.category == JobCategory.VISA_ONSITE:
        return (
            f"Having delivered QA automation for US, UK, and global clients, I am an {availability} "
            f"and ready to relocate onsite to {job.country or 'your location'} with visa sponsorship."
        )
    if job.category == JobCategory.REMOTE:
        return (
            f"I have worked closely with distributed Agile teams across time zones and am an {availability} "
            "for remote roles."
        )
    return (
        f"I am an {availability} for this {job.work_mode.lower()} opportunity in {job.location or 'India'}."
    )


def build_email_content(job: JobListing, profile: CandidateProfile) -> tuple[str, str]:
    """Create unique, structured, resume-grounded email subject and body tailored per job."""
    company = (job.company or "your team").strip()
    greeting = f"Dear {job.hr_name}," if job.hr_name else "Dear Hiring Team,"
    project_story = _pick_relevant_project_narrative(job)
    tech_line = _job_specific_focus_line(job, profile)
    context_line = _role_context_sentence(job, profile)

    if job.is_freelance or job.category == JobCategory.FREELANCE:
        subject = f"Immediate Joiner | Freelance QA / Testing: {job.title} - {profile.full_name} ({profile.experience_years} Yrs)"
    elif job.visa_sponsored or job.category == JobCategory.VISA_ONSITE:
        subject = f"Immediate Joiner | {job.title} ({job.country or 'Visa Relocation'}) - {profile.full_name} ({profile.experience_years} Yrs QA)"
    else:
        subject = f"Immediate Joiner | Application for {job.title} at {company} - {profile.full_name} ({profile.experience_years} Yrs QA)"

    body_lines = [
        greeting,
        "",
        (
            f"I hope you are doing well. I am writing to apply for the {job.title} position at {company}"
            f"{f' ({job.location})' if job.location else ''}."
        ),
        "",
        (
            f"With {profile.experience_years} years of hands-on Manual & Automation QA experience "
            f"at {profile.current_company} and {profile.previous_company}, I bring a strong mix of "
            f"automation engineering, thorough functional/regression testing, and SQL/ETL validation ({profile.education})."
        ),
        "",
        "Key Highlights Tailored to This Role:",
        f"• Relevant Project Experience: {project_story}",
        f"• Core QA & Automation Stack: {tech_line}",
        "• Testing & Tools: Manual, Functional, Regression, Smoke, Sanity, Integration, Exploratory & Cross-Browser Testing; SQL (joins/aggregations/ETL validation); JIRA, Micro Focus ALM, Git/GitLab/GitHub.",
        "• AI-Accelerated QA: Leverage GitHub Copilot, Claude, and ChatGPT to speed up test case design, POM scripting, and log analysis while following strict data-safety practices.",
        f"• Availability: {context_line}",
        "",
        "I have attached my updated resume for your consideration and would appreciate the opportunity to speak with you.",
        "",
        "Warm regards,",
        profile.full_name,
        profile.headline,
        f"Notice Period: {profile.notice_period_or_availability}",
        f"Mobile / WhatsApp: {profile.phone}",
        f"Email: {profile.email}",
        f"LinkedIn: {profile.linkedin}",
    ]
    return subject, "\n".join(body_lines)


def build_compact_email_content(job: JobListing, profile: CandidateProfile) -> tuple[str, str]:
    """Create a compact job-specific subject and body that fits comfortably inside URL limits."""
    company = (job.company or "your team").strip()
    greeting = f"Dear {job.hr_name}," if job.hr_name else "Dear Hiring Team,"
    skills_str = ", ".join(_matching_resume_highlights(job, profile)[:4])
    context_line = _role_context_sentence(job, profile)
    subject = f"Immediate Joiner | {job.title[:50]} at {company[:20]} - {profile.full_name}"
    body = (
        f"{greeting}\n\n"
        f"Applying for {job.title} at {company}. "
        f"{profile.experience_years} yrs QA Automation ({skills_str}) at {profile.current_company} & {profile.previous_company}. "
        f"{context_line}\n\n"
        "Please find my resume attached.\n\n"
        f"Regards,\n{profile.full_name}\n{profile.phone} | {profile.email}"
    )
    return subject, body


def build_gmail_compose_url(
    job: JobListing,
    profile: CandidateProfile,
    to_email: str | None = None,
    account_index: int = 0,
) -> str:
    """Build a compact https:// Gmail web-compose URL with To, Subject, and tailored Body."""
    recipient = (to_email if to_email is not None else (job.hr_emails[0] if job.hr_emails else "")).strip()
    subject, body = build_compact_email_content(job, profile)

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

    short_subject = f"Application: {job.title[:45]} - {profile.full_name}"
    short_body = (
        f"Dear {job.hr_name or 'Hiring Team'},\n\n"
        f"Applying for {job.title[:50]} at {job.company or 'your team'}. "
        f"{profile.experience_years} yrs QA Automation (Selenium, Java, Cypress, TestNG).\n"
        "Resume attached.\n\n"
        f"{profile.full_name} | {profile.phone}"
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
        f"I have {profile.experience_years} yrs of QA Automation experience ({skills_line}) "
        f"at {profile.current_company} & {profile.previous_company} and am an Immediate Joiner. "
        f"May I share my resume here or at your email? "
        f"- {profile.full_name} ({profile.email})"
    )
    url = f"https://wa.me/{wa_digits}?text={quote(text, safe='')}"
    if len(url) <= MAX_WHATSAPP_URL_LENGTH:
        return url
    compact = (
        f"{greeting} Interested in {job.title[:60]} at {company[:40]}. "
        f"{profile.experience_years} yrs QA Automation (Selenium, Java, Cypress, TestNG, SQL), Immediate Joiner. "
        f"May I share my resume? - {profile.full_name} ({profile.email})"
    )
    return f"https://wa.me/{wa_digits}?text={quote(compact, safe='')}"


def build_linkedin_hr_search_url(company: str) -> str | None:
    """Build a direct LinkedIn people-search URL for recruiters/HR at a company."""
    clean_company = (company or "").strip()
    if not clean_company or clean_company.lower().startswith(("see ", "company")):
        return None
    query = quote(f"Technical Recruiter HR {clean_company}", safe="")
    return f"https://www.linkedin.com/search/results/people/?keywords={query}"


def build_job_inline_keyboard(job: JobListing, profile: CandidateProfile) -> list[list[dict[str, Any]]]:
    """Build Telegram InlineKeyboardButton rows for Gmail, WhatsApp, LinkedIn HR lookup, and Apply URL."""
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

    last_row: list[dict[str, Any]] = []
    apply_url = (job.apply_url or job.source_url or "").strip()
    if apply_url.startswith(("http://", "https://")) and " " not in apply_url:
        last_row.append({"text": "🔗 Apply Job", "url": apply_url})
    linkedin_hr_url = build_linkedin_hr_search_url(job.company)
    if linkedin_hr_url:
        last_row.append({"text": "🔍 Find HR on LinkedIn", "url": linkedin_hr_url})
    if last_row:
        rows.append(last_row)
    return rows
