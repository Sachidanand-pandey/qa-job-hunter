"""Extract HR / recruiter emails, phone numbers, and names from job text or pages."""

from __future__ import annotations

import html
import json
import re
from typing import Any
from urllib.parse import unquote

from bs4 import BeautifulSoup
import httpx

from qa_job_hunter.models import ContactInfo

EMAIL_RE = re.compile(r"\b[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,24}\b")

# Obfuscated email patterns common on HN / recruiter posts: "hr [at] company [dot] com".
OBFUSCATED_EMAIL_RE = re.compile(
    r"(?i)\b([a-z0-9._%+\-]+)\s*(?:\[\s*at\s*\]|\(\s*at\s*\)|\s+at\s+)\s*"
    r"([a-z0-9.\-]+)\s*(?:\[\s*dot\s*\]|\(\s*dot\s*\)|\s+dot\s+)\s*([a-z]{2,12})\b"
)

WHATSAPP_LINK_RE = re.compile(
    r"(?i)(?:https?://)?(?:wa\.me/|api\.whatsapp\.com/send\?phone=)(\+?\d{10,15})"
)

# International numbers with explicit country calling code.
INTL_PHONE_RE = re.compile(
    r"(?<!\d)"
    r"\+(?:91|1|44|49|31|33|34|39|41|43|45|46|47|48|61|64|65|81|971|351|353|358)"
    r"[\s.\-]?(?:\(?\d{1,5}\)?[\s.\-]?){2,5}\d{2,5}"
    r"(?!\d)"
)

# Labeled phone numbers (even without +, e.g. Indian 10-digit mobile numbers).
LABELED_PHONE_RE = re.compile(
    r"(?i)(?:phone|ph|tel|telephone|mobile|mob|whatsapp|call|contact(?:\s+no\.?)?|hr(?:\s+no\.?)?)"
    r"[\s:\-]{1,4}"
    r"(\+?\d[\d\s.\-()]{8,18}\d)"
)

# Bare Indian mobile numbers only when HR/contact keywords appear near them.
INDIAN_MOBILE_RE = re.compile(r"(?<!\d)(?:\+91[\s\-]?|0)?[6-9]\d{4}[\s\-]?\d{5}(?!\d)")

CONTACT_CONTEXT_RE = re.compile(
    r"(?i)\b(?:hr|recruiter|hiring|talent|call|whatsapp|mobile|phone|contact|reach\s+out|share\s+cv|send\s+resume)\b"
)

RECRUITER_NAME_RE = re.compile(
    r"(?i)\b(?:recruiter|hr[ \t]*contact|contact[ \t]*person|point[ \t]*of[ \t]*contact|hiring[ \t]*manager|talent[ \t]*partner)"
    r"[ \t]*[:\-][ \t]*"
    r"([A-Z][a-zA-Z'.\-]{1,20}(?:[ \t]+[A-Z][a-zA-Z'.\-]{1,20}){1,2})"
)

IGNORED_EMAIL_LOCAL_PARTS = {
    "noreply",
    "no-reply",
    "donotreply",
    "do-not-reply",
    "mailer-daemon",
    "postmaster",
    "bounce",
    "unsubscribe",
    "privacy",
    "gdpr",
    "dpo",
    "legal",
    "dmca",
    "abuse",
    "security",
    "vulnerability",
    "accessibility",
    "compliance",
    "webmaster",
}

IGNORED_EMAIL_DOMAINS = {
    "example.com",
    "example.org",
    "example.net",
    "test.com",
    "email.com",
    "domain.com",
    "yourdomain.com",
    "sentry.io",
    "wixpress.com",
    "schema.org",
    "w3.org",
    "placeholder.com",
}

ASSET_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css", ".js", ".woff", ".woff2")


def html_to_text(raw_html: str) -> str:
    """Convert HTML or plain text into clean normalized plain text."""
    if not raw_html:
        return ""
    unescaped = html.unescape(raw_html)
    if "<" in unescaped and ">" in unescaped:
        soup = BeautifulSoup(unescaped, "html.parser")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        text = soup.get_text(separator="\n")
    else:
        text = unescaped
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def _is_valid_hr_email(email: str) -> bool:
    cleaned = email.strip().lower()
    if "@" not in cleaned or cleaned.endswith(ASSET_EXTENSIONS):
        return False
    local, domain = cleaned.split("@", 1)
    if local in IGNORED_EMAIL_LOCAL_PARTS or any(
        bad in local for bad in ("noreply", "no-reply", "donotreply", "do-not-reply")
    ):
        return False
    if domain in IGNORED_EMAIL_DOMAINS or domain.endswith(".sentry.io") or domain.endswith(".wixpress.com"):
        return False
    return "." in domain


def _normalize_phone(raw_phone: str) -> str | None:
    cleaned = re.sub(r"\s+", " ", raw_phone).strip()
    digits = re.sub(r"\D", "", cleaned)
    if not (10 <= len(digits) <= 15):
        return None
    # Filter dummy / repeated digits and obvious sequential placeholders.
    if len(set(digits)) <= 2:
        return None
    if digits in {"1234567890", "0123456789", "9876543210"}:
        return None
    # Reject 4-digit year ranges accidentally matched without separators (e.g. 20242025..).
    if digits.startswith(("19", "20")) and len(digits) == 8:
        return None
    has_plus = cleaned.startswith("+")
    return f"+{digits}" if has_plus else digits


def _extract_mailto_and_tel(raw_html: str) -> tuple[list[str], list[str]]:
    emails: list[str] = []
    phones: list[str] = []
    if "<" not in raw_html:
        return emails, phones
    soup = BeautifulSoup(html.unescape(raw_html), "html.parser")
    for link in soup.find_all("a", href=True):
        href = unquote(link["href"].strip())
        lower = href.lower()
        if lower.startswith("mailto:"):
            candidate = href[7:].split("?")[0].strip()
            if _is_valid_hr_email(candidate) and candidate.lower() not in emails:
                emails.append(candidate.lower())
        elif lower.startswith("tel:"):
            norm = _normalize_phone(href[4:].split("?")[0].strip())
            if norm and norm not in phones:
                phones.append(norm)
    return emails, phones


def _extract_jsonld_contacts(raw_html: str) -> ContactInfo:
    info = ContactInfo()
    if "application/ld+json" not in raw_html.lower():
        return info
    soup = BeautifulSoup(raw_html, "html.parser")
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw_json = (script.string or "").strip()
        if not raw_json:
            continue
        try:
            payload = json.loads(raw_json)
        except json.JSONDecodeError:
            continue
        _walk_json_for_contacts(payload, info)
    return info


def _walk_json_for_contacts(node: Any, info: ContactInfo) -> None:
    if isinstance(node, list):
        for item in node:
            _walk_json_for_contacts(item, info)
        return
    if not isinstance(node, dict):
        return
    for key, val in node.items():
        lk = str(key).lower()
        if lk in {"email", "contactemail"} and isinstance(val, str) and _is_valid_hr_email(val):
            email_val = val.strip().lower()
            if email_val not in info.emails:
                info.emails.append(email_val)
        elif lk in {"telephone", "phone", "contactphone"} and isinstance(val, str):
            norm = _normalize_phone(val)
            if norm and norm not in info.phones:
                info.phones.append(norm)
        elif isinstance(val, (dict, list)):
            _walk_json_for_contacts(val, info)


def extract_contacts_from_text(
    raw_content: str,
    seed_emails: list[str] | None = None,
    seed_phones: list[str] | None = None,
) -> ContactInfo:
    """Extract recruiter emails, phone numbers, and contact name from HTML or text."""
    info = ContactInfo()

    for email in seed_emails or []:
        if _is_valid_hr_email(email):
            cleaned = email.strip().lower()
            if cleaned not in info.emails:
                info.emails.append(cleaned)

    for phone in seed_phones or []:
        norm = _normalize_phone(phone)
        if norm and norm not in info.phones:
            info.phones.append(norm)

    if not raw_content:
        return info

    # 1. Structured mailto:/tel: and JSON-LD hints when HTML is present.
    mailto_emails, tel_phones = _extract_mailto_and_tel(raw_content)
    for email in mailto_emails:
        if email not in info.emails:
            info.emails.append(email)
    for phone in tel_phones:
        if phone not in info.phones:
            info.phones.append(phone)

    if "<script" in raw_content.lower():
        info.merge(_extract_jsonld_contacts(raw_content))

    # 2. Text-based extraction on cleaned lines.
    text = html_to_text(raw_content)

    for match in EMAIL_RE.findall(text):
        cleaned = match.lower()
        if _is_valid_hr_email(cleaned) and cleaned not in info.emails:
            info.emails.append(cleaned)

    for local, domain_name, tld in OBFUSCATED_EMAIL_RE.findall(text):
        candidate = f"{local}@{domain_name}.{tld}".lower()
        if _is_valid_hr_email(candidate) and candidate not in info.emails:
            info.emails.append(candidate)

    for wa_digits in WHATSAPP_LINK_RE.findall(raw_content):
        norm = _normalize_phone(f"+{wa_digits.lstrip('+')}")
        if norm and norm not in info.phones:
            info.phones.append(norm)

    for match in INTL_PHONE_RE.findall(text):
        norm = _normalize_phone(match)
        if norm and norm not in info.phones:
            info.phones.append(norm)

    for match in LABELED_PHONE_RE.findall(text):
        norm = _normalize_phone(match)
        if norm and norm not in info.phones:
            info.phones.append(norm)

    for line in text.splitlines():
        if CONTACT_CONTEXT_RE.search(line):
            for match in INDIAN_MOBILE_RE.findall(line):
                norm = _normalize_phone(match)
                if norm and norm not in info.phones:
                    info.phones.append(norm)

    name_match = RECRUITER_NAME_RE.search(text)
    if name_match:
        info.recruiter_name = name_match.group(1).strip()

    # Prioritize HR/recruiting mailboxes ahead of generic info@ addresses.
    priority_prefixes = ("hr@", "recruit", "talent", "careers@", "jobs@", "hiring@", "people@")
    info.emails.sort(
        key=lambda addr: (0 if addr.startswith(priority_prefixes) else 1, addr)
    )
    return info


async def fetch_page_contacts(
    client: httpx.AsyncClient,
    url: str,
    timeout_seconds: float = 10.0,
) -> ContactInfo:
    """Politely fetch a public job page and extract any publicly posted HR contacts."""
    if not url or not url.startswith(("http://", "https://")):
        return ContactInfo()
    try:
        response = await client.get(url, timeout=timeout_seconds, follow_redirects=True)
        if response.status_code != 200:
            return ContactInfo()
        content_type = response.headers.get("content-type", "").lower()
        if "html" not in content_type and "text" not in content_type:
            return ContactInfo()
        info = extract_contacts_from_text(response.text)
        info.contact_url = str(response.url)
        return info
    except httpx.HTTPError:
        return ContactInfo()
