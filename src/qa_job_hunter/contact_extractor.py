"""Extract HR / recruiter emails, phone numbers, and names from job text or pages."""

from __future__ import annotations

import asyncio
import html
import json
import re
from typing import Any
from urllib.parse import unquote, urljoin, urlparse

from bs4 import BeautifulSoup
import httpx

from qa_job_hunter.models import ContactInfo, is_generic_company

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
    r"(?i)(?:phone|ph|tel|telephone|mobile|mob|whatsapp|call|contact(?:\s+no\.?)?|hr(?:\s+no\.?)?|ta(?:\s+no\.?)?)"
    r"[\s:\-]{1,4}"
    r"(\+?\d[\d\s.\-()]{8,18}\d)"
)

# Bare Indian mobile numbers only when HR/contact keywords appear near them.
INDIAN_MOBILE_RE = re.compile(r"(?<!\d)(?:\+91[\s\-]?|0)?[6-9]\d{4}[\s\-]?\d{5}(?!\d)")

CONTACT_CONTEXT_RE = re.compile(
    r"(?i)\b(?:hr|hrbp|recruiter|hiring|talent(?:\s+acquisition)?|ta\b|people\s*(?:ops|partner|team)|"
    r"call|whatsapp|mobile|phone|contact|reach\s+out|share\s+(?:cv|resume|profile)|"
    r"send\s+(?:cv|resume)|drop\s+(?:cv|resume))\b"
)

RECRUITER_NAME_RE = re.compile(
    r"(?i)\b(?:recruiter|"
    r"talent[ \t]*acquisition(?:[ \t]+(?:lead|partner|specialist|manager|coordinator|head|executive))?|"
    r"talent[ \t]*(?:partner|lead|specialist|head)|"
    r"recruiting[ \t]*(?:lead|manager|partner)|"
    r"hrbp|people[ \t]*(?:partner|lead|ops)|"
    r"hr[ \t]*(?:contact|manager|lead|partner|executive|head|generalist)?|"
    r"contact[ \t]*person|point[ \t]*of[ \t]*contact|hiring[ \t]*manager)"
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
    "sales",
    "marketing",
    "billing",
    "invoice",
    "press",
    "media",
    "pr",
    "investors",
    "investor",
    "partnerships",
    "support",
    "help",
    "feedback",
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
    "arbeitnow.com",
    "arbeitnow.nl",
    "jobicy.com",
    "remotive.com",
    "remoteok.com",
    "himalayas.app",
    "workingnomads.com",
    "landing.jobs",
    "greenhouse.io",
    "lever.co",
    "ashbyhq.com",
    "weworkremotely.com",
    "adzuna.com",
}

JOB_PORTAL_HOST_KEYWORDS = (
    "qajobsindia.com",
    "arbeitnow.",
    "jobicy.com",
    "remotive.com",
    "remoteok.com",
    "himalayas.app",
    "workingnomads.com",
    "landing.jobs",
    "weworkremotely.com",
    "themuse.com",
    "startup.jobs",
    "naukri.com",
    "indeed.",
    "glassdoor.",
    "foundit.",
    "monsterindia.com",
    "monster.com",
    "shine.com",
    "timesjobs.com",
    "freshersworld.com",
    "apna.co",
    "workindia.",
    "ziprecruiter.",
    "jooble.",
    "talent.com",
    "internshala.com",
    "cutshort.io",
    "instahyre.com",
    "wellfound.com",
    "angel.co",
    "hirist.",
    "dice.com",
    "simplyhired.",
    "adzuna.",
    "t.me",
    "telegram.me",
    "news.ycombinator.com",
    "reddit.com",
    "linkedin.com",
    "bit.ly",
    "tinyurl.com",
    "rb.gy",
    "ow.ly",
    "shorturl.",
)

DIRECT_ATS_HOST_KEYWORDS = (
    "greenhouse.io",
    "lever.co",
    "ashbyhq.com",
    "workable.com",
    "smartrecruiters.com",
    "recruitee.com",
    "myworkdayjobs.com",
    "myworkdaysite.com",
    "bamboohr.com",
    "icims.com",
    "breezy.hr",
    "jazzhr.com",
    "applytojob.com",
    "zohorecruit.",
    "darwinbox.",
    "keka.com",
    "greythr.com",
    "freshteam.com",
    "teamtailor.com",
    "pinpointhq.com",
    "personio.",
    "gem.com",
    "jobvite.com",
    "successfactors.",
    "taleo.net",
    "rippling.com",
    "proteammate.com",
    "eightfold.ai",
    "oraclecloud.com",
    "skillate.com",
    "dover.com",
    "hire.withgoogle.com",
)

SOCIAL_OR_INFRA_HOST_KEYWORDS = (
    "twitter.com",
    "x.com",
    "facebook.com",
    "fbcdn.net",
    "facebook.net",
    "instagram.com",
    "youtube.com",
    "youtu.be",
    "github.com",
    "wa.me",
    "whatsapp.com",
    "telegram.org",
    "discord.gg",
    "slack.com",
    "google.com",
    "googletagmanager.com",
    "fonts.googleapis.com",
    "fonts.gstatic.com",
    "ajax.googleapis.com",
    "googlesyndication.com",
    "googleadservices.com",
    "doubleclick.net",
    "apple.com",
    "play.google.com",
    "cloudflare.com",
    "w3.org",
    "schema.org",
    "wordpress.org",
    "wp.com",
    "gravatar.com",
    "yoast.com",
    "rankmath.com",
    "cookiebot.com",
    "onetrust.com",
    "sentry.io",
    "hotjar.com",
    "hubspot.com",
    "cdnjs.cloudflare.com",
    "jsdelivr.net",
    "unpkg.com",
    "typekit.net",
    "fontawesome.com",
    "twimg.com",
    "istqb.org",
    "astqb.org",
    "selenium.dev",
    "playwright.dev",
    "cypress.io",
    "python.org",
    "postman.com",
    "wikipedia.org",
    "w3schools.com",
    "medium.com",
    "dev.to",
    "stackoverflow.com",
    "npmjs.com",
    "pypi.org",
    "example.org",
    "example.net",
    "placeholder.com",
)

NON_COMPANY_HOST_KEYWORDS = (
    *JOB_PORTAL_HOST_KEYWORDS,
    *DIRECT_ATS_HOST_KEYWORDS,
    *SOCIAL_OR_INFRA_HOST_KEYWORDS,
)

RECRUITING_EMAIL_PREFIXES = (
    "hr@",
    "hr.",
    "hr_",
    "hr-",
    "hrd@",
    "humanresource",
    "human-resource",
    "recruit",
    "talent",
    "ta@",
    "ta.",
    "ta_",
    "ta-",
    "careers@",
    "career@",
    "jobs@",
    "hiring@",
    "people",
    "staffing",
    "join@",
    "joinus",
    "workwithus",
    "apply@",
    "resume@",
    "cv@",
)

ASSET_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css", ".js", ".woff", ".woff2", ".pdf")

_COMPANY_STOP_WORDS = {
    "pvt",
    "ltd",
    "limited",
    "inc",
    "llc",
    "gmbh",
    "corp",
    "corporation",
    "india",
    "technologies",
    "technology",
    "tech",
    "solutions",
    "solution",
    "services",
    "service",
    "systems",
    "system",
    "software",
    "labs",
    "lab",
    "consulting",
    "consultancy",
    "group",
    "global",
    "private",
    "llp",
    "b.v",
    "bv",
}

_SOFT_404_RE = re.compile(r"(?i)\b(?:404|page\s+not\s+found|not\s+found|domain\s+for\s+sale|buy\s+this\s+domain)\b")
_CAREERS_PATH_HINT_RE = re.compile(r"(?i)(?:career|careers|jobs|hiring|apply|join-us|work-with-us|openings|positions|vacanc|talent)")
_PORTAL_REDIRECT_HINT_RE = re.compile(r"(?i)(?:/l/|/r/|/redirect|/apply|/out/|/go/)")
_NON_JOB_NAV_PATH_RE = re.compile(
    r"(?i)(?:/services?(?:/|$)|/hire-|/case-stud|/blog(?:/|$)|/privacy|/terms|/cookie|"
    r"/pricing|/view-plans|/free-signup|/login|/signup|/register|/white-paper|"
    r"/industries|/products?(?:/|$)|/solutions?(?:/|$)|/qa-en(?:/|$)|/en-us/?$)"
)
_JOB_LISTING_PATH_RE = re.compile(
    r"(?i)(?:/career[s]?/[^/#?]+|/job[s]?/[^/#?]+|/opening[s]?/[^/#?]+|/position[s]?/[^/#?]+|/role[s]?/[^/#?]+|/apply)"
)
FREE_EMAIL_DOMAINS = {
    "gmail.com",
    "googlemail.com",
    "yahoo.com",
    "yahoo.co.in",
    "yahoo.in",
    "outlook.com",
    "hotmail.com",
    "live.com",
    "msn.com",
    "icloud.com",
    "me.com",
    "proton.me",
    "protonmail.com",
    "rediffmail.com",
    "zoho.com",
    "yandex.com",
    "aol.com",
    "gmx.com",
    "mail.com",
}
_JOB_TITLE_NOISE_WORDS = {
    "job",
    "jobs",
    "in",
    "at",
    "for",
    "and",
    "or",
    "with",
    "the",
    "a",
    "an",
    "to",
    "of",
    "years",
    "year",
    "yrs",
    "yr",
    "exp",
    "experience",
    "remote",
    "hybrid",
    "onsite",
    "wfh",
    "work",
    "from",
    "home",
    "india",
    "pan",
    "delhi",
    "ncr",
    "gurgaon",
    "gurugram",
    "noida",
    "ghaziabad",
    "faridabad",
    "mohali",
    "chandigarh",
    "bengaluru",
    "bangalore",
    "pune",
    "hyderabad",
    "chennai",
    "mumbai",
    "ahmedabad",
    "kochi",
    "trichy",
    "udupi",
    "strictly",
    "immediate",
    "hiring",
    "urgently",
    "full",
    "part",
    "time",
    "contract",
    "freelance",
}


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


def _decode_cf_email(hex_str: str) -> str:
    """Decode Cloudflare email-protection XOR hex string."""
    cleaned = re.sub(r"[^0-9a-fA-F]", "", (hex_str or "").strip())
    if len(cleaned) < 4 or len(cleaned) % 2 != 0:
        return ""
    try:
        key = int(cleaned[:2], 16)
        chars = [chr(int(cleaned[i : i + 2], 16) ^ key) for i in range(2, len(cleaned), 2)]
        return "".join(chars).strip().lower()
    except ValueError:
        return ""


def _extract_mailto_and_tel(raw_html: str) -> tuple[list[str], list[str]]:
    emails: list[str] = []
    phones: list[str] = []
    if "<" not in raw_html:
        return emails, phones
    soup = BeautifulSoup(html.unescape(raw_html), "html.parser")
    for cf_node in soup.select("[data-cfemail]"):
        decoded = _decode_cf_email(str(cf_node.get("data-cfemail") or ""))
        if _is_valid_hr_email(decoded) and decoded not in emails:
            emails.append(decoded)
    for link in soup.find_all("a", href=True):
        href = unquote(link["href"].strip())
        lower = href.lower()
        if "/cdn-cgi/l/email-protection#" in lower:
            decoded = _decode_cf_email(href.split("#", 1)[1])
            if _is_valid_hr_email(decoded) and decoded not in emails:
                emails.append(decoded)
        elif lower.startswith("mailto:"):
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
    info.emails.sort(
        key=lambda addr: (0 if addr.startswith(RECRUITING_EMAIL_PREFIXES) else 1, addr)
    )
    return info


async def fetch_page_contacts(
    client: httpx.AsyncClient,
    url: str,
    timeout_seconds: float = 10.0,
) -> tuple[ContactInfo, str]:
    """Politely fetch a public job page and extract HR contacts plus raw HTML for site discovery."""
    if not url or not url.startswith(("http://", "https://")):
        return ContactInfo(), ""
    try:
        response = await client.get(url, timeout=timeout_seconds, follow_redirects=True)
        if response.status_code != 200:
            return ContactInfo(), ""
        content_type = response.headers.get("content-type", "").lower()
        if "html" not in content_type and "text" not in content_type:
            return ContactInfo(), ""
        info = extract_contacts_from_text(response.text)
        info.contact_url = str(response.url)
        return info, response.text
    except httpx.HTTPError:
        return ContactInfo(), ""


def _parse_http_host(candidate_url: str) -> str:
    try:
        parsed = urlparse((candidate_url or "").strip())
    except ValueError:
        return ""
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    return parsed.netloc.split(":", 1)[0].lower()


def _host_matches(host: str, keywords: tuple[str, ...]) -> bool:
    for kw in keywords:
        if kw.endswith("."):
            if kw in host:
                return True
        elif host == kw or host.endswith(f".{kw}"):
            return True
    return False


def is_job_portal_url(candidate_url: str) -> bool:
    """Return True when the URL belongs to a third-party job portal/aggregator rather than a company."""
    host = _parse_http_host(candidate_url)
    if not host:
        return False
    return _host_matches(host, JOB_PORTAL_HOST_KEYWORDS)


def is_direct_ats_url(candidate_url: str) -> bool:
    """Return True when the URL points to a company-owned official ATS board (Greenhouse, Lever, etc.)."""
    host = _parse_http_host(candidate_url)
    if not host:
        return False
    return _host_matches(host, DIRECT_ATS_HOST_KEYWORDS)


def is_company_apply_url(candidate_url: str) -> bool:
    """Return True when URL is a direct company website or direct company ATS (not a paid/third-party job portal)."""
    cleaned = (candidate_url or "").strip()
    host = _parse_http_host(cleaned)
    if not host:
        return False
    if cleaned.lower().split("?", 1)[0].endswith(ASSET_EXTENSIONS):
        return False
    if host == "forms.gle" or (host == "docs.google.com" and "/forms" in cleaned.lower()):
        return True
    if _host_matches(host, JOB_PORTAL_HOST_KEYWORDS):
        return False
    if _host_matches(host, DIRECT_ATS_HOST_KEYWORDS):
        return True
    if _host_matches(host, SOCIAL_OR_INFRA_HOST_KEYWORDS):
        return False
    return True


def select_company_apply_url(apply_url: str, source_url: str = "") -> str:
    """Return the direct company/ATS apply URL if present, never returning a third-party job portal."""
    for candidate in (apply_url, source_url):
        cleaned = (candidate or "").strip()
        if cleaned and is_company_apply_url(cleaned):
            return cleaned
    return ""


def _is_company_website_url(candidate_url: str) -> bool:
    host = _parse_http_host(candidate_url)
    if not host:
        return False
    if _host_matches(host, NON_COMPANY_HOST_KEYWORDS):
        return False
    if candidate_url.lower().split("?", 1)[0].endswith(ASSET_EXTENSIONS):
        return False
    return True


def _company_match_tokens(company_name: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9]+", (company_name or "").lower())
    distinctive = [t for t in tokens if len(t) >= 3 and t not in _COMPANY_STOP_WORDS]
    return distinctive or [t for t in tokens if len(t) >= 3]


def _extract_jsonld_urls(raw_html: str) -> list[str]:
    urls: list[str] = []
    if "application/ld+json" not in raw_html.lower():
        return urls
    soup = BeautifulSoup(raw_html, "html.parser")

    def _walk(node: Any) -> None:
        if isinstance(node, list):
            for it in node:
                _walk(it)
            return
        if not isinstance(node, dict):
            return
        org = node.get("hiringOrganization")
        if isinstance(org, dict):
            for k in ("sameAs", "url"):
                val = org.get(k)
                if isinstance(val, str) and val.startswith(("http://", "https://")):
                    urls.append(val.strip())
                elif isinstance(val, list):
                    for item in val:
                        if isinstance(item, str) and item.startswith(("http://", "https://")):
                            urls.append(item.strip())
        for k in ("sameAs", "url"):
            val = node.get(k)
            if isinstance(val, str) and val.startswith(("http://", "https://")):
                urls.append(val.strip())
        for val in node.values():
            if isinstance(val, (dict, list)):
                _walk(val)

    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw_json = (script.string or "").strip()
        if not raw_json:
            continue
        try:
            _walk(json.loads(raw_json))
        except json.JSONDecodeError:
            continue
    return urls


def company_origin_from_emails(emails: list[str]) -> str | None:
    """Derive a company website origin from any non-free corporate HR/TA email."""
    for email in emails:
        cleaned = (email or "").strip().lower()
        if "@" not in cleaned:
            continue
        domain = cleaned.split("@", 1)[1]
        if domain in FREE_EMAIL_DOMAINS or domain in IGNORED_EMAIL_DOMAINS:
            continue
        candidate = f"https://{domain}"
        if _is_company_website_url(candidate):
            return candidate
    return None


def _job_title_tokens(job_title: str) -> list[str]:
    """Extract normalized role tokens from a job title, expanding QA/SDET/Testing aliases."""
    raw_words = re.findall(r"[a-z0-9]+", (job_title or "").lower())
    tokens: list[str] = []
    for word in raw_words:
        if len(word) < 2 or word in _JOB_TITLE_NOISE_WORDS or word.isdigit():
            continue
        if word not in tokens:
            tokens.append(word)
    expanded = list(tokens)
    if "qa" in tokens:
        for alt in ("quality", "tester", "testing"):
            if alt not in expanded:
                expanded.append(alt)
    if "quality" in tokens and "qa" not in expanded:
        expanded.append("qa")
    if "sdet" in tokens:
        for alt in ("automation", "test", "testing", "qa"):
            if alt not in expanded:
                expanded.append(alt)
    if any(w in tokens for w in ("test", "tester", "testing")):
        for alt in ("qa", "quality", "test", "testing", "tester"):
            if alt not in expanded:
                expanded.append(alt)
    return expanded


def _is_careers_page(final_url: str, raw_html: str) -> bool:
    """Verify URL or page heading genuinely represents a careers / jobs / ATS board."""
    if is_direct_ats_url(final_url):
        return True
    parsed = urlparse((final_url or "").strip())
    host = parsed.netloc.split(":", 1)[0].lower()
    if host.startswith(("careers.", "jobs.", "talent.")):
        return True
    path = parsed.path or ""
    if path and path != "/" and _CAREERS_PATH_HINT_RE.search(path) and not _NON_JOB_NAV_PATH_RE.search(path):
        return True
    if raw_html and "<" in raw_html:
        soup = BeautifulSoup(raw_html[:20000], "html.parser")
        title_txt = soup.title.get_text(" ", strip=True).lower() if soup.title else ""
        h1_txt = " ".join(h.get_text(" ", strip=True).lower() for h in soup.find_all("h1")[:2])
        heading_blob = f"{title_txt} {h1_txt}"
        if any(
            kw in heading_blob
            for kw in ("career", "careers", "job openings", "open positions", "current openings", "work with us", "join our team")
        ):
            return True
    return False


def _extract_jsonld_job_url(raw_html: str, page_url: str, title_tokens: list[str]) -> str | None:
    if "application/ld+json" not in raw_html.lower() or not title_tokens:
        return None
    soup = BeautifulSoup(raw_html, "html.parser")
    qa_markers = {"qa", "sdet", "quality", "test", "testing", "tester", "automation"}

    def _walk(node: Any) -> str | None:
        if isinstance(node, list):
            for item in node:
                found = _walk(item)
                if found:
                    return found
            return None
        if not isinstance(node, dict):
            return None
        if str(node.get("@type") or "").lower() == "jobposting":
            title_val = str(node.get("title") or "").lower()
            url_val = str(node.get("url") or "").strip()
            if url_val and is_company_apply_url(url_val):
                words = set(re.findall(r"[a-z0-9]+", title_val))
                overlap = [t for t in title_tokens if t in words]
                if len(overlap) >= 2 and (any(q in overlap for q in qa_markers) or not (qa_markers & set(title_tokens))):
                    return urljoin(page_url, url_val) if page_url else url_val
        for val in node.values():
            if isinstance(val, (dict, list)):
                found = _walk(val)
                if found:
                    return found
        return None

    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw_json = (script.string or "").strip()
        if not raw_json:
            continue
        try:
            found = _walk(json.loads(raw_json))
            if found:
                return found
        except json.JSONDecodeError:
            continue
    return None


def extract_matching_job_url(
    raw_html: str,
    page_url: str,
    job_title: str = "",
) -> str | None:
    """Find the specific company job-posting URL on a careers/ATS page matching job_title."""
    if not raw_html or not job_title:
        return None
    title_tokens = _job_title_tokens(job_title)
    if not title_tokens:
        return None

    if jurl := _extract_jsonld_job_url(raw_html, page_url, title_tokens):
        return jurl
    if "<" not in raw_html:
        return None

    qa_markers = {"qa", "sdet", "quality", "test", "testing", "tester", "automation"}
    expects_qa = bool(qa_markers & set(title_tokens))
    norm_page = (page_url or "").split("#", 1)[0].rstrip("/")

    soup = BeautifulSoup(html.unescape(raw_html), "html.parser")
    scored: list[tuple[int, str]] = []
    for link in soup.find_all("a", href=True):
        raw_href = str(link["href"]).strip()
        if not raw_href or raw_href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        href = urljoin(page_url, raw_href) if page_url else raw_href
        clean_href = href.split("#", 1)[0].rstrip("/")
        if clean_href == norm_page or not is_company_apply_url(href):
            continue
        parsed = urlparse(href)
        path = parsed.path or ""
        if _NON_JOB_NAV_PATH_RE.search(path) and not is_direct_ats_url(href):
            continue

        anchor_txt = link.get_text(" ", strip=True)
        card_txt = ""
        parent = link.parent
        for _ in range(3):
            if parent is None or getattr(parent, "name", "") in {"body", "html", "main"}:
                break
            if len(parent.find_all("a", href=True)) > 2:
                break
            ptxt = parent.get_text(" ", strip=True)
            if len(ptxt) <= 220:
                card_txt = ptxt
            parent = parent.parent

        path_words = path.replace("/", " ").replace("-", " ").replace("_", " ")
        blob = f"{anchor_txt} {card_txt} {path_words}".lower()
        looks_like_job_link = (
            is_direct_ats_url(href)
            or bool(_JOB_LISTING_PATH_RE.search(path))
            or any(w in anchor_txt.lower() for w in ("apply", "view job", "view role", "openings"))
        )
        if not looks_like_job_link:
            continue
        # Avoid matching generic "/contact" Apply buttons when searching for specific role links.
        if path.rstrip("/").lower() in {"/contact", "/contact-us"}:
            continue

        blob_words = set(re.findall(r"[a-z0-9]+", blob))
        matches = [t for t in title_tokens if t in blob_words]
        if expects_qa and not any(q in matches for q in qa_markers):
            continue
        score = len(matches) * 20
        if is_direct_ats_url(href):
            score += 20
        if _JOB_LISTING_PATH_RE.search(path):
            score += 15
        if len(matches) >= 2 and score >= 50:
            scored.append((score, href))

    if not scored:
        return None
    scored.sort(key=lambda item: item[0], reverse=True)
    return scored[0][1]


def extract_direct_apply_url(
    raw_html: str,
    page_url: str,
    company_name: str = "",
) -> str | None:
    """Extract a direct company-site or official ATS apply link from a portal page or description."""
    if not raw_html:
        return None
    tokens = _company_match_tokens(company_name)
    from_portal = is_job_portal_url(page_url)
    min_anchor_score = 45 if from_portal else 30
    scored: list[tuple[int, str]] = []

    for jurl in _extract_jsonld_urls(raw_html):
        if is_direct_ats_url(jurl):
            scored.append((100, jurl))
        elif _is_company_website_url(jurl) and not _NON_JOB_NAV_PATH_RE.search(urlparse(jurl).path):
            scored.append((70, jurl))

    if "<" in raw_html:
        soup = BeautifulSoup(html.unescape(raw_html), "html.parser")
        for link in soup.find_all("a", href=True):
            raw_href = str(link["href"]).strip()
            if not raw_href or raw_href.startswith(("#", "mailto:", "tel:", "javascript:")):
                continue
            href = urljoin(page_url, raw_href) if page_url else raw_href
            if not is_company_apply_url(href):
                continue
            path = urlparse(href).path or ""
            if _NON_JOB_NAV_PATH_RE.search(path) and not is_direct_ats_url(href):
                continue
            host = _parse_http_host(href)
            label = " ".join(
                [
                    link.get_text(" ", strip=True),
                    str(link.get("title") or ""),
                    str(link.get("aria-label") or ""),
                    " ".join(link.get("class") or []) if isinstance(link.get("class"), list) else str(link.get("class") or ""),
                ]
            ).lower()
            score = 10
            if is_direct_ats_url(href):
                score += 80
            if any(w in label for w in ("apply", "career", "company", "website", "official", "openings", "join", "work with us")):
                score += 45
            if _CAREERS_PATH_HINT_RE.search(path):
                score += 30
            if tokens and any(t in host for t in tokens):
                score += 35
            if score >= min_anchor_score:
                scored.append((score, href))

    for match in re.findall(r"https?://[a-zA-Z0-9.\-]+(?:/[^\s\"'<>)]*)?", raw_html):
        cleaned = match.rstrip(".,;:")
        if not is_company_apply_url(cleaned):
            continue
        path = urlparse(cleaned).path or ""
        if _NON_JOB_NAV_PATH_RE.search(path) and not is_direct_ats_url(cleaned):
            continue
        host = _parse_http_host(cleaned)
        score = 5
        if is_direct_ats_url(cleaned):
            score += 75
        if _CAREERS_PATH_HINT_RE.search(path):
            score += 25
        if tokens and any(t in host for t in tokens):
            score += 30
        if score >= (45 if from_portal else 30):
            scored.append((score, cleaned))

    if not scored:
        return None
    scored.sort(key=lambda item: item[0], reverse=True)
    return scored[0][1]


def extract_company_origin(
    raw_html: str,
    page_url: str,
    company_name: str = "",
) -> str | None:
    """Identify the hiring company's own website origin from a job page, JSON-LD, or ATS page."""
    if _is_company_website_url(page_url):
        parsed = urlparse(page_url)
        return f"{parsed.scheme}://{parsed.netloc}"

    if not raw_html:
        return None
    tokens = _company_match_tokens(company_name)
    from_portal = is_job_portal_url(page_url)
    candidates: list[tuple[int, str]] = []

    for jurl in _extract_jsonld_urls(raw_html):
        if _is_company_website_url(jurl):
            parsed = urlparse(jurl)
            candidates.append((90, f"{parsed.scheme}://{parsed.netloc}"))

    if "<" in raw_html:
        soup = BeautifulSoup(html.unescape(raw_html), "html.parser")
        for link in soup.find_all("a", href=True):
            href = urljoin(page_url, str(link["href"]).strip()) if page_url else str(link["href"]).strip()
            if not _is_company_website_url(href):
                continue
            parsed = urlparse(href)
            origin = f"{parsed.scheme}://{parsed.netloc}"
            host = parsed.netloc.lower()
            label = link.get_text(" ", strip=True).lower()
            score = 10
            if tokens and any(t in host for t in tokens):
                score += 60
            if any(w in label for w in ("company", "website", "career", "about", "official", "apply", "home")):
                score += 30
            if _CAREERS_PATH_HINT_RE.search(href):
                score += 20
            if not from_portal or score >= 40:
                candidates.append((score, origin))

    for match in re.findall(r"https?://[a-zA-Z0-9.\-]+(?:/[^\s\"'<>)]*)?", raw_html):
        if _is_company_website_url(match):
            parsed = urlparse(match)
            origin = f"{parsed.scheme}://{parsed.netloc}"
            host = parsed.netloc.lower()
            score = 5 + (55 if tokens and any(t in host for t in tokens) else 0)
            if not from_portal or score >= 60:
                candidates.append((score, origin))

    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1]


def _page_looks_like_soft_404(raw_html: str) -> bool:
    stripped = (raw_html or "").strip()
    if len(stripped) < 12:
        return True
    soup = BeautifulSoup(stripped[:16000], "html.parser")
    title_text = soup.title.get_text(" ", strip=True) if soup.title else ""
    h1_text = " ".join(h.get_text(" ", strip=True) for h in soup.find_all("h1")[:2])
    if _SOFT_404_RE.search(title_text) or _SOFT_404_RE.search(h1_text):
        return True
    if "@" not in stripped and len(stripped) < 200 and _SOFT_404_RE.search(soup.get_text(" ", strip=True)):
        return True
    return False


async def resolve_portal_apply_redirect(
    client: httpx.AsyncClient,
    raw_html: str,
    page_url: str,
    timeout_seconds: float = 8.0,
) -> tuple[str | None, ContactInfo, str]:
    """Follow portal-internal Apply redirect buttons (e.g. /l/, /apply) to reach the real company site."""
    candidates: list[str] = []
    if page_url and _PORTAL_REDIRECT_HINT_RE.search(urlparse(page_url).path):
        candidates.append(page_url)

    if raw_html and "<" in raw_html:
        soup = BeautifulSoup(html.unescape(raw_html), "html.parser")
        for link in soup.find_all("a", href=True):
            href = urljoin(page_url, str(link["href"]).strip()) if page_url else str(link["href"]).strip()
            if not href.startswith(("http://", "https://")):
                continue
            label = link.get_text(" ", strip=True).lower()
            if ("apply" in label or _PORTAL_REDIRECT_HINT_RE.search(urlparse(href).path)) and is_job_portal_url(href):
                if href not in candidates:
                    candidates.append(href)

    for target in candidates[:2]:
        try:
            resp = await client.get(target, timeout=timeout_seconds, follow_redirects=True)
            final_url = str(resp.url)
            if resp.status_code == 200 and is_company_apply_url(final_url):
                info = extract_contacts_from_text(resp.text)
                info.contact_url = final_url
                info.company_apply_url = final_url
                return final_url, info, resp.text
        except httpx.HTTPError:
            continue
    return None, ContactInfo(), ""


def _candidate_company_domains(company_name: str) -> list[str]:
    raw = (company_name or "").strip()
    if not raw or is_generic_company(raw):
        return []
    candidates: list[str] = []

    domain_match = re.search(r"\b([a-z0-9][a-z0-9\-]{1,40}\.(?:ai|io|in|co|com|org|net|tech|dev))\b", raw.lower())
    if domain_match:
        candidates.append(domain_match.group(1))

    words = re.findall(r"[a-z0-9]+", raw.lower())
    core_words = [w for w in words if w not in _COMPANY_STOP_WORDS] or words
    slug_full = "".join(words)
    slug_core = "".join(core_words)
    kebab_core = "-".join(core_words) if len(core_words) >= 2 else ""
    slugs: list[str] = []
    for s in (slug_core, slug_full, kebab_core):
        if len(s) >= 3 and s not in slugs:
            slugs.append(s)

    tlds = [".ai", ".com", ".in", ".io"] if "ai" in words else [".com", ".in", ".io"]
    for s in slugs[:3]:
        for tld in tlds:
            dom = f"{s}{tld}"
            if dom not in candidates:
                candidates.append(dom)
    return candidates[:6]


def _header_matches_tokens(raw_html: str, tokens: list[str]) -> bool:
    soup = BeautifulSoup(raw_html[:25000], "html.parser")
    og_site = soup.find("meta", attrs={"property": "og:site_name"})
    header_blob = " ".join(
        [
            soup.title.get_text(" ", strip=True) if soup.title else "",
            str(og_site.get("content") or "") if og_site else "",
            " ".join(h.get_text(" ", strip=True) for h in soup.find_all("h1")[:2]),
        ]
    ).lower()
    return any(tok in header_blob for tok in tokens)


async def _probe_single_origin(
    client: httpx.AsyncClient,
    domain: str,
    tokens: list[str],
    timeout_seconds: float,
) -> str | None:
    req_timeout = httpx.Timeout(timeout_seconds, connect=min(2.5, timeout_seconds))
    urls = [f"https://{domain}"]
    if not domain.startswith("www."):
        urls.append(f"https://www.{domain}")
    for origin in urls:
        try:
            resp = await client.get(origin, timeout=req_timeout, follow_redirects=True)
            if resp.status_code != 200:
                continue
            ctype = resp.headers.get("content-type", "").lower()
            if "html" not in ctype and "text" not in ctype:
                continue
            if _page_looks_like_soft_404(resp.text):
                continue
            if _header_matches_tokens(resp.text, tokens) and _is_company_website_url(str(resp.url)):
                parsed = urlparse(str(resp.url))
                return f"{parsed.scheme}://{parsed.netloc}"
            # If bare domain responded with 200 without match, no need to retry www. unless different host.
            if resp.status_code == 200:
                break
        except httpx.HTTPError:
            continue
    return None


async def discover_company_origin_by_name(
    client: httpx.AsyncClient,
    company_name: str,
    timeout_seconds: float = 4.0,
) -> str | None:
    """Concurrently probe likely official company domains and verify title/brand match."""
    tokens = _company_match_tokens(company_name)
    if not tokens:
        return None
    domains = _candidate_company_domains(company_name)
    if not domains:
        return None
    results = await asyncio.gather(
        *(_probe_single_origin(client, d, tokens, timeout_seconds) for d in domains),
        return_exceptions=True,
    )
    for res in results:
        if isinstance(res, str) and res:
            return res
    return None


async def discover_ats_job_url(
    client: httpx.AsyncClient,
    company_name: str,
    job_title: str = "",
    timeout_seconds: float = 4.0,
) -> str | None:
    """Probe public ATS JSON endpoints by company slug for an exact matching open job listing."""
    raw = (company_name or "").strip()
    if not raw or is_generic_company(raw):
        return None
    words = re.findall(r"[a-z0-9]+", raw.lower())
    core_words = [w for w in words if w not in _COMPANY_STOP_WORDS] or words
    slug_core = "".join(core_words)
    if len(slug_core) < 3:
        return None
    slugs = [slug_core]
    if len(core_words) >= 2:
        kebab = "-".join(core_words)
        if kebab not in slugs:
            slugs.append(kebab)

    title_tokens = _job_title_tokens(job_title)
    qa_markers = {"qa", "sdet", "quality", "test", "testing", "tester", "automation"}
    expects_qa = bool(qa_markers & set(title_tokens)) if title_tokens else True
    req_timeout = httpx.Timeout(timeout_seconds, connect=min(2.5, timeout_seconds))

    def _score_posting(posting_title: str) -> int:
        words_set = set(re.findall(r"[a-z0-9]+", (posting_title or "").lower()))
        if not words_set:
            return 0
        if title_tokens:
            overlap = [t for t in title_tokens if t in words_set]
            if expects_qa and not any(q in overlap for q in qa_markers):
                return 0
            return len(overlap)
        return 2 if (qa_markers & words_set) else 0

    endpoints_by_slug: list[tuple[str, str, str]] = []
    for slug in slugs[:2]:
        endpoints_by_slug.extend(
            [
                (slug, "greenhouse", f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"),
                (slug, "lever", f"https://api.lever.co/v0/postings/{slug}?mode=json"),
                (slug, "ashby", f"https://api.ashbyhq.com/posting-api/job-board/{slug}"),
                (slug, "smartrecruiters", f"https://api.smartrecruiters.com/v1/companies/{slug}/postings"),
                (slug, "recruitee", f"https://{slug}.recruitee.com/api/offers/"),
            ]
        )

    async def _query(slug: str, kind: str, url: str) -> tuple[int, str] | None:
        try:
            r = await client.get(url, timeout=req_timeout)
            if r.status_code != 200 or "json" not in r.headers.get("content-type", "").lower():
                return None
            data = r.json()
        except (httpx.HTTPError, ValueError):
            return None

        best_score = 0
        best_url = ""
        items: list[tuple[str, str]] = []
        if kind == "greenhouse" and isinstance(data, dict):
            items = [(str(it.get("title") or ""), str(it.get("absolute_url") or "")) for it in (data.get("jobs") or []) if isinstance(it, dict)]
        elif kind == "lever" and isinstance(data, list):
            items = [(str(it.get("text") or ""), str(it.get("hostedUrl") or "")) for it in data if isinstance(it, dict)]
        elif kind == "ashby" and isinstance(data, dict):
            items = [(str(it.get("title") or ""), str(it.get("jobUrl") or "")) for it in (data.get("jobs") or []) if isinstance(it, dict)]
        elif kind == "smartrecruiters" and isinstance(data, dict):
            for it in (data.get("content") or []):
                if not isinstance(it, dict):
                    continue
                jid = str(it.get("id") or "").strip()
                comp_id = str(((it.get("company") or {}).get("identifier")) or slug).strip()
                items.append((str(it.get("name") or ""), f"https://jobs.smartrecruiters.com/{comp_id}/{jid}" if jid else ""))
        elif kind == "recruitee" and isinstance(data, dict):
            items = [(str(it.get("title") or ""), str(it.get("careers_url") or "")) for it in (data.get("offers") or []) if isinstance(it, dict)]

        for ptitle, purl in items:
            if not purl or not is_company_apply_url(purl):
                continue
            sc = _score_posting(ptitle)
            if sc > best_score:
                best_score = sc
                best_url = purl
        return (best_score, best_url) if best_score >= 2 and best_url else None

    hits = await asyncio.gather(*(_query(s, k, u) for s, k, u in endpoints_by_slug), return_exceptions=True)
    valid = [h for h in hits if isinstance(h, tuple)]
    if valid:
        valid.sort(key=lambda item: item[0], reverse=True)
        return valid[0][1]
    return None


def _merge_ta_contacts(target: ContactInfo, incoming: ContactInfo) -> None:
    ta_emails = [e for e in incoming.emails if e.startswith(RECRUITING_EMAIL_PREFIXES)]
    for email in ta_emails:
        if email not in target.emails:
            target.emails.append(email)
    for phone in incoming.phones:
        if phone not in target.phones:
            target.phones.append(phone)
    if not target.recruiter_name and incoming.recruiter_name:
        target.recruiter_name = incoming.recruiter_name


def _extract_homepage_careers_links(raw_html: str, home_url: str) -> list[str]:
    if not raw_html or "<" not in raw_html:
        return []
    soup = BeautifulSoup(html.unescape(raw_html), "html.parser")
    scored: list[tuple[int, str]] = []
    home_host = _parse_http_host(home_url).removeprefix("www.")
    for link in soup.find_all("a", href=True):
        raw_href = str(link["href"]).strip()
        if not raw_href or raw_href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        href = urljoin(home_url, raw_href)
        if not is_company_apply_url(href):
            continue
        parsed = urlparse(href)
        path = parsed.path or ""
        host = parsed.netloc.split(":", 1)[0].lower()
        if _NON_JOB_NAV_PATH_RE.search(path) and not is_direct_ats_url(href):
            continue
        label = link.get_text(" ", strip=True).lower()
        score = 0
        if is_direct_ats_url(href):
            score += 90
        if host.startswith(("careers.", "jobs.")) and (not home_host or home_host in host):
            score += 75
        if _CAREERS_PATH_HINT_RE.search(path):
            score += 55
        if any(w in label for w in ("career", "careers", "jobs", "openings", "hiring", "join us", "work with us")):
            score += 35
        if score >= 55 and href.rstrip("/") != home_url.rstrip("/"):
            scored.append((score, href))
    scored.sort(key=lambda item: item[0], reverse=True)
    unique: list[str] = []
    for _, url in scored:
        if url not in unique:
            unique.append(url)
    return unique[:4]


async def fetch_company_recruiting_contacts(
    client: httpx.AsyncClient,
    company_origin: str,
    timeout_seconds: float = 6.0,
    job_title: str = "",
    company_name: str = "",
    careers_pages_out: list[tuple[str, str]] | None = None,
) -> ContactInfo:
    """Inspect a company's careers/jobs/contact pages for HR contacts and exact job/careers URL."""
    discovered = ContactInfo()
    if not company_origin:
        return discovered

    req_timeout = httpx.Timeout(timeout_seconds, connect=min(3.0, timeout_seconds))
    parsed_origin = urlparse(company_origin.strip())
    base_origin = f"{parsed_origin.scheme}://{parsed_origin.netloc}" if parsed_origin.scheme and parsed_origin.netloc else company_origin.rstrip("/")
    base_host = (parsed_origin.netloc.split(":", 1)[0].lower()).removeprefix("www.")

    candidate_careers: list[str] = [
        urljoin(base_origin + "/", p)
        for p in ("careers", "jobs", "career", "openings", "current-openings", "join-us", "work-with-us")
    ]
    if base_host and not base_host.startswith(("careers.", "jobs.")):
        candidate_careers.append(f"https://careers.{base_host}/")
        candidate_careers.append(f"https://jobs.{base_host}/")

    # Fetch landing page once to discover localized paths (e.g. /in-en), footer/nav careers links, and emails.
    home_html = ""
    home_final = base_origin + "/"
    try:
        home_resp = await client.get(base_origin + "/", timeout=req_timeout, follow_redirects=True)
        if (
            home_resp.status_code == 200
            and ("html" in home_resp.headers.get("content-type", "").lower() or "text" in home_resp.headers.get("content-type", "").lower())
            and not _page_looks_like_soft_404(home_resp.text)
        ):
            home_html = home_resp.text
            home_final = str(home_resp.url)
            _merge_ta_contacts(discovered, extract_contacts_from_text(home_html))
            discovered_nav = _extract_homepage_careers_links(home_html, home_final)
            parsed_hf = urlparse(home_final)
            regional_careers: list[str] = []
            if parsed_hf.path and parsed_hf.path.strip("/"):
                regional_careers.append(urljoin(home_final.rstrip("/") + "/", "careers"))
                regional_careers.append(urljoin(home_final.rstrip("/") + "/", "jobs"))
            # Put homepage-discovered careers/ATS links and regional paths ahead of generic guesses.
            prioritized = [*discovered_nav, *regional_careers, *candidate_careers]
            seen_u: set[str] = set()
            candidate_careers = []
            for cu in prioritized:
                cu_norm = cu.rstrip("/")
                if cu_norm not in seen_u:
                    seen_u.add(cu_norm)
                    candidate_careers.append(cu)
    except httpx.HTTPError:
        pass

    visited_careers_pages: list[tuple[str, str]] = []
    verified_careers_url = ""
    matched_job_url = ""

    if home_html:
        if job_title:
            if mj := extract_matching_job_url(home_html, home_final, job_title):
                matched_job_url = mj
        if _is_careers_page(home_final, home_html):
            verified_careers_url = home_final
            visited_careers_pages.append((home_final, home_html))

    async def _fetch_valid_html(target: str) -> tuple[str, str] | None:
        try:
            resp = await client.get(target, timeout=req_timeout, follow_redirects=True)
            if resp.status_code != 200:
                return None
            ctype = resp.headers.get("content-type", "").lower()
            if "html" not in ctype and "text" not in ctype:
                return None
            if _page_looks_like_soft_404(resp.text):
                return None
            return str(resp.url), resp.text
        except httpx.HTTPError:
            return None

    # Fetch priority careers paths concurrently first; only probe fallback paths/subdomains if needed.
    burst1 = candidate_careers[:5]
    burst2 = candidate_careers[5:]
    fetched_pages: list[tuple[str, str]] = []
    for batch in (burst1, burst2):
        if not batch or (verified_careers_url and (discovered.emails or matched_job_url)):
            break
        if batch is burst2 and verified_careers_url:
            break
        batch_results = await asyncio.gather(*(_fetch_valid_html(u) for u in batch), return_exceptions=True)
        for item in batch_results:
            if isinstance(item, tuple):
                fetched_pages.append(item)

    for final_url, page_html in fetched_pages:
        if not is_company_apply_url(final_url):
            continue
        _merge_ta_contacts(discovered, extract_contacts_from_text(page_html))
        is_careers = _is_careers_page(final_url, page_html)
        if is_careers:
            visited_careers_pages.append((final_url, page_html))
            if not verified_careers_url:
                verified_careers_url = final_url

        if job_title and not matched_job_url and is_careers:
            if mj := extract_matching_job_url(page_html, final_url, job_title):
                matched_job_url = mj
                job_info, _ = await fetch_page_contacts(client, mj, timeout_seconds=timeout_seconds)
                _merge_ta_contacts(discovered, job_info)

        if is_careers:
            linked_apply = extract_direct_apply_url(page_html, final_url, company_name)
            if linked_apply and linked_apply.rstrip("/") != final_url.rstrip("/") and (
                is_direct_ats_url(linked_apply) or _CAREERS_PATH_HINT_RE.search(linked_apply)
            ):
                ats_info, ats_html = await fetch_page_contacts(client, linked_apply, timeout_seconds=timeout_seconds)
                _merge_ta_contacts(discovered, ats_info)
                if ats_html:
                    visited_careers_pages.append((linked_apply, ats_html))
                    if job_title and not matched_job_url:
                        if mj := extract_matching_job_url(ats_html, linked_apply, job_title):
                            matched_job_url = mj
                if not verified_careers_url or is_direct_ats_url(linked_apply):
                    verified_careers_url = linked_apply

        if verified_careers_url and (discovered.emails or matched_job_url):
            break

    if not discovered.has_direct_contact:
        contact_targets = [urljoin(base_origin + "/", p) for p in ("contact", "contact-us", "about", "about-us")]
        contact_results = await asyncio.gather(*(_fetch_valid_html(u) for u in contact_targets), return_exceptions=True)
        for item in contact_results:
            if not isinstance(item, tuple):
                continue
            c_url, c_html = item
            _merge_ta_contacts(discovered, extract_contacts_from_text(c_html))
            if discovered.emails:
                discovered.contact_url = c_url
                break

    if discovered.emails and not discovered.contact_url:
        discovered.contact_url = verified_careers_url or home_final

    best_apply = matched_job_url or verified_careers_url
    if best_apply and is_company_apply_url(best_apply):
        discovered.company_apply_url = best_apply

    if careers_pages_out is not None:
        careers_pages_out.extend(visited_careers_pages)
    return discovered
