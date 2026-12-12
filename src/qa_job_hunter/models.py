"""Core data models for QA Job Hunter."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
import hashlib
import re
from typing import Any


class JobCategory(str, Enum):
    """High-level job bucket matching the user's target criteria."""

    FREELANCE = "Freelance / Contract"
    VISA_ONSITE = "Visa Sponsored Onsite"
    REMOTE = "Remote"
    INDIA = "India"
    OTHER = "Other"


@dataclass(slots=True)
class ContactInfo:
    """HR / recruiter contact details extracted from a job posting or page."""

    emails: list[str] = field(default_factory=list)
    phones: list[str] = field(default_factory=list)
    recruiter_name: str | None = None
    contact_url: str | None = None

    @property
    def has_direct_contact(self) -> bool:
        """Return True when at least one email or phone number was found."""
        return bool(self.emails or self.phones)

    def merge(self, other: ContactInfo) -> None:
        """Merge unique emails, phones, and fallback metadata from another ContactInfo."""
        for email in other.emails:
            if email not in self.emails:
                self.emails.append(email)
        for phone in other.phones:
            if phone not in self.phones:
                self.phones.append(phone)
        if not self.recruiter_name and other.recruiter_name:
            self.recruiter_name = other.recruiter_name
        if not self.contact_url and other.contact_url:
            self.contact_url = other.contact_url


@dataclass(slots=True)
class RawJob:
    """Unfiltered job record returned by a collector before classification."""

    source: str
    external_id: str
    title: str
    company: str
    location: str
    description: str
    apply_url: str
    source_url: str = ""
    posted_at: str = ""
    salary: str = ""
    remote_hint: bool | None = None
    visa_hint: bool | None = None
    work_mode_hint: str = ""
    employment_type_hint: str = ""
    tags: list[str] = field(default_factory=list)
    country_hint: str = ""
    raw_emails: list[str] = field(default_factory=list)
    raw_phones: list[str] = field(default_factory=list)


@dataclass(slots=True)
class JobListing:
    """Normalized, filtered, and enriched QA Automation job listing."""

    dedup_key: str
    source: str
    external_id: str
    title: str
    company: str
    location: str
    country: str
    category: JobCategory
    work_mode: str
    visa_sponsored: bool
    experience_text: str
    min_exp_years: float | None
    max_exp_years: float | None
    experience_match: str
    employment_type: str = "Full-Time"
    is_freelance: bool = False
    skills: list[str] = field(default_factory=list)
    salary: str = ""
    posted_at: str = ""
    apply_url: str = ""
    source_url: str = ""
    description: str = ""
    hr_emails: list[str] = field(default_factory=list)
    hr_phones: list[str] = field(default_factory=list)
    hr_name: str = ""
    score: int = 0
    is_new: bool = True
    first_seen_at: str = ""
    last_seen_at: str = ""

    @property
    def has_hr_contact(self) -> bool:
        """Return True if at least one HR/recruiter email or phone was extracted."""
        return bool(self.hr_emails or self.hr_phones)

    def to_dict(self) -> dict[str, Any]:
        """Serialize listing to a JSON-friendly dictionary."""
        data = asdict(self)
        data["category"] = self.category.value
        return data


def _normalize_token(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def build_dedup_key(company: str, title: str, location: str, apply_url: str) -> str:
    """Build a stable deduplication hash across sources and daily runs."""
    norm_company = _normalize_token(company)
    norm_title = _normalize_token(title)
    norm_loc = _normalize_token(location)
    generic_company = norm_company in {"", "company", "see telegram post", "company see post"}
    if not generic_company and norm_title:
        base = f"{norm_company}|{norm_title}"
    elif norm_title and norm_loc:
        base = f"{norm_title}|{norm_loc[:40]}"
    else:
        base = apply_url.strip().lower()
    return hashlib.sha256(base.encode("utf-8")).hexdigest()[:24]
