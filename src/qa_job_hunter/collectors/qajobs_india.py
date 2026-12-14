"""Public QAJobsIndia collector (WordPress public job posts + daily free email-apply pages)."""

from __future__ import annotations

import asyncio
from datetime import datetime
import html
import re
from typing import Any

from bs4 import BeautifulSoup
import httpx

from qa_job_hunter.collectors.base import BaseCollector, CollectorResult, get_json_safe
from qa_job_hunter.contact_extractor import html_to_text
from qa_job_hunter.models import RawJob

_GENERIC_COMPANY_RE = re.compile(
    r"(?i)^(?:a\s+(?:growing|leading|reputed|fast[\-\s]growing|top|global)\s+(?:company|organization|firm|startup)|"
    r"an?\s+(?:it|tech|software|multinational)\s+company|confidential|client)$"
)
_LEAD_COMPANY_RE = re.compile(
    r"^.*:\s*([^:\n]{2,80}?)\s+is\s+hiring\s+(?:a|an)\s+",
    re.IGNORECASE,
)
_LEAD_LOC_RE = re.compile(
    r"\bis\s+hiring\s+.+?\s+in\s+(.+?)\s+(?:for\s+candidates|with\s+\d)",
    re.IGNORECASE,
)
_BODY_LOCATIONS_RE = re.compile(r"(?im)^locations?\s*:\s*([^\n.]{2,180})")
_FAQ_LOC_RE = re.compile(r"(?i)this\s+job\s+is\s+based\s+in\s+([^.\n]{2,160})\.")
_WORK_TYPE_RE = re.compile(r"(?i)work\s+type\s*:\s*([^\n.]{2,80})")
_TITLE_LOC_JOB_IN_RE = re.compile(r"(?i)\bjob\s+in\s+([^(\n]+?)(?:\s*\(|$)")
_TITLE_LOC_DASH_RE = re.compile(r"\s+[–—-]\s+([^(\n:]+?)(?:\s*\(|$)")
_FREE_URL_DATE_RE = re.compile(r"free-qa-jobs-(\d{1,2}-[a-z]+-\d{4})", re.IGNORECASE)
_MAILTO_RE = re.compile(r"^mailto:([^?\s]+)", re.IGNORECASE)


def _strip_tags(raw: str) -> str:
    if not raw:
        return ""
    unescaped = html.unescape(raw)
    if "<" in unescaped and ">" in unescaped:
        return BeautifulSoup(unescaped, "html.parser").get_text(" ", strip=True)
    return re.sub(r"\s+", " ", unescaped).strip()


def _extract_pre_toc_description(content_html: str) -> tuple[str, str]:
    """Return (clean_job_body_text, faq_text) excluding SEO boilerplate."""
    if not content_html:
        return "", ""
    soup = BeautifulSoup(html.unescape(content_html), "html.parser")
    faq_el = soup.select_one(".qvs-faq")
    faq_text = faq_el.get_text(" ", strip=True) if faq_el else ""

    toc = soup.find(id="rank-math-toc") or soup.select_one(".qvs-toc")
    if toc is not None:
        parts: list[str] = []
        for sib in toc.previous_siblings:
            txt = sib.get_text(" ", strip=True) if hasattr(sib, "get_text") else str(sib).strip()
            if txt:
                parts.append(txt)
        parts.reverse()
        if parts:
            return "\n".join(parts), faq_text

    full_text = html_to_text(content_html)
    marker = re.split(r"(?im)^table\s+of\s+contents$", full_text, maxsplit=1)[0]
    return marker.strip(), faq_text


def _clean_location_candidate(loc: str) -> str:
    cleaned = re.sub(r"\s+", " ", (loc or "")).strip(" .|,-–—")
    cleaned = re.split(
        r"(?i)\s+(?:interview\s+date|interview\s+time|joining|required\s+skills|"
        r"work\s+mode|experience|ctc|salary|job\s+description|with\s+the\s+following|for\s+candidates)\b",
        cleaned,
        maxsplit=1,
    )[0].strip(" .|,-–—:")
    return cleaned[:160]


def _parse_qaji_item(item: dict[str, Any]) -> RawJob | None:
    post_id = str(item.get("id") or "").strip()
    link = str(item.get("link") or "").strip()
    raw_title = _strip_tags(((item.get("title") or {}).get("rendered")) or "")
    if not raw_title or not link:
        return None

    content_html = str(((item.get("content") or {}).get("rendered")) or "")
    clean_body, faq_text = _extract_pre_toc_description(content_html)
    if not clean_body:
        clean_body = _strip_tags(((item.get("excerpt") or {}).get("rendered")) or "")

    # Extract company name from intro lead sentence.
    company = "Hiring Company (QAJobsIndia)"
    lead_match = _LEAD_COMPANY_RE.search(clean_body)
    if lead_match:
        cand = lead_match.group(1).strip(" .,-")
        if cand and not _GENERIC_COMPANY_RE.match(cand) and len(cand) <= 80:
            company = cand

    # Extract location cleanly, preferring explicit multi-city Locations lines over truncated title cities.
    location = ""
    if m := _BODY_LOCATIONS_RE.search(clean_body):
        location = _clean_location_candidate(m.group(1))
    if not location and faq_text:
        if m := _FAQ_LOC_RE.search(faq_text):
            location = _clean_location_candidate(m.group(1))
    if not location:
        if m := _LEAD_LOC_RE.search(clean_body):
            location = _clean_location_candidate(m.group(1))
    if not location:
        if m := _TITLE_LOC_JOB_IN_RE.search(raw_title):
            location = _clean_location_candidate(m.group(1))
        elif m := _TITLE_LOC_DASH_RE.search(raw_title):
            cand_loc = _clean_location_candidate(m.group(1))
            if not re.search(r"(?i)\b(?:manual|automation|qa|sdet|testing)\b", cand_loc):
                location = cand_loc
    if not location:
        location = "India"

    work_mode_hint = ""
    mode_blob = f"{clean_body}\n{faq_text}"
    if wm := _WORK_TYPE_RE.search(mode_blob):
        wt = wm.group(1).lower()
        if "remote" in wt or "work from home" in wt:
            work_mode_hint = "Remote"
        elif "hybrid" in wt:
            work_mode_hint = "Hybrid"
        elif "onsite" in wt or "office" in wt:
            work_mode_hint = "Onsite"
    elif re.search(r"(?i)\b(?:work\s+from\s+home|wfh|100%\s+remote|fully\s+remote)\b", clean_body):
        work_mode_hint = "Remote"
    elif re.search(r"(?i)\bhybrid\b", clean_body):
        work_mode_hint = "Hybrid"

    remote_hint = True if work_mode_hint == "Remote" else None
    return RawJob(
        source="QAJobsIndia",
        external_id=f"qaji:{post_id or link}",
        title=raw_title,
        company=company,
        location=location,
        description=clean_body,
        apply_url=link,
        source_url=link,
        posted_at=str(item.get("date") or "").strip(),
        remote_hint=remote_hint,
        work_mode_hint=work_mode_hint,
        country_hint="IN",
    )


def _extract_date_from_free_url(page_url: str) -> str:
    match = _FREE_URL_DATE_RE.search(page_url or "")
    if not match:
        return ""
    try:
        return datetime.strptime(match.group(1), "%d-%B-%Y").strftime("%Y-%m-%d")
    except ValueError:
        return ""


def _parse_free_daily_page(page_url: str, page_html: str) -> list[RawJob]:
    """Parse public daily free job cards (which publish direct mailto: HR emails)."""
    soup = BeautifulSoup(html.unescape(page_html), "html.parser")
    posted_at = _extract_date_from_free_url(page_url)
    jobs: list[RawJob] = []
    seen_cards: set[str] = set()

    for anchor in soup.find_all("a", href=True):
        href = str(anchor["href"]).strip()
        mail_match = _MAILTO_RE.match(href)
        if not mail_match:
            continue
        hr_email = mail_match.group(1).strip().lower()

        # Walk up to the enclosing single-job card without crossing into sibling job cards.
        card = anchor
        for _ in range(8):
            if card.parent is None:
                break
            if len(card.parent.find_all("a", href=_MAILTO_RE)) > 1:
                break
            parent_text = card.parent.get_text(" ", strip=True)
            if len(parent_text) > 5000:
                break
            card = card.parent
            if re.search(r"(?i)\bJOB\s+\d+\s+OF\s+\d+\b", parent_text):
                break

        lines = [re.sub(r"\s+", " ", ln).strip() for ln in card.get_text("\n").splitlines()]
        lines = [ln for ln in lines if ln]
        if not lines:
            continue

        # Extract labeled fields from card lines.
        location = ""
        experience = ""
        work_mode = ""
        title = ""
        company = ""
        desc_lines: list[str] = []
        in_desc = False
        skip_prefixes = ("hr email", "apply via email", "view full job page")

        idx = 0
        while idx < len(lines):
            ln = lines[idx]
            low = ln.lower()
            if re.match(r"(?i)^(?:job\s+\d+\s+of\s+\d+|free\s+qa\s+job\b)", ln):
                idx += 1
                continue
            if not title:
                if low in skip_prefixes:
                    idx += 1
                    continue
                title = ln
                idx += 1
                continue
            if not company and low not in {"remote", "onsite", "hybrid", "location", "experience", "work mode", "job description"}:
                company = ln
                idx += 1
                continue
            if low == "location" and idx + 1 < len(lines):
                location = lines[idx + 1]
                idx += 2
                continue
            if low == "experience" and idx + 1 < len(lines):
                experience = lines[idx + 1]
                idx += 2
                continue
            if low in {"work mode", "work mode:"} and idx + 1 < len(lines):
                work_mode = lines[idx + 1]
                idx += 2
                continue
            if low == "job description":
                in_desc = True
                idx += 1
                continue
            if low in {"hr email", "apply via email", "want daily 100+ qa jobs?"}:
                in_desc = False
                if low == "want daily 100+ qa jobs?":
                    break
            elif in_desc:
                desc_lines.append(ln)
            idx += 1

        if not title:
            continue

        if company and (len(company) > 55 or re.search(r"(?i)\b(?:is\s+looking\s+for|is\s+hiring|job\s+details)\b", company)):
            m_co = re.match(r"^(.{2,60}?)\s+is\s+(?:looking\s+for|hiring)\b", company, re.IGNORECASE)
            if m_co:
                company = m_co.group(1).strip(" .,-")
            else:
                desc_lines.insert(0, company)
                company = ""

        card_url = page_url
        for link_el in card.find_all("a", href=True):
            lh = str(link_el["href"]).strip()
            if "/daily-qa-jobs/free-qa-jobs-" in lh or "/job/" in lh:
                card_url = lh
                break

        dedup_token = f"{title.lower()}|{company.lower()}|{hr_email}"
        if dedup_token in seen_cards:
            continue
        seen_cards.add(dedup_token)

        description = "\n".join(
            part
            for part in [
                f"Experience: {experience}" if experience else "",
                f"Location: {location}" if location else "",
                f"Work Mode: {work_mode}" if work_mode else "",
                "\n".join(desc_lines),
            ]
            if part
        )
        loc_display = location or work_mode or "India"
        is_remote = "remote" in f"{loc_display} {work_mode}".lower()
        jobs.append(
            RawJob(
                source="QAJobsIndia-Free",
                external_id=f"qaji-free:{dedup_token}",
                title=title,
                company=company or "Hiring Company (QAJobsIndia)",
                location=loc_display,
                description=description,
                apply_url=card_url,
                source_url=page_url,
                posted_at=posted_at,
                remote_hint=True if is_remote else None,
                work_mode_hint=work_mode,
                country_hint="IN" if "usa" not in loc_display.lower() and "united states" not in loc_display.lower() else "",
                raw_emails=[hr_email],
            )
        )
    return jobs


class QAJobsIndiaCollector(BaseCollector):
    """Collect public India QA/SDET jobs (including NCR & Mohali) from QAJobsIndia."""

    name = "QAJobsIndia"
    API_URL = "https://qajobsindia.com/wp-json/wp/v2/qaji_job"
    TG_CHANNEL_URL = "https://t.me/s/dailyjobs2024"
    DEFAULT_CITY_SEARCHES = (
        "",
        "gurgaon",
        "gurugram",
        "noida",
        "delhi",
        "mohali",
        "chandigarh",
    )

    def __init__(
        self,
        city_searches: tuple[str, ...] | list[str] | None = None,
        per_page: int = 30,
        max_free_daily_pages: int = 3,
    ) -> None:
        self.city_searches = tuple(city_searches) if city_searches is not None else self.DEFAULT_CITY_SEARCHES
        self.per_page = per_page
        self.max_free_daily_pages = max_free_daily_pages

    async def collect(self, client: httpx.AsyncClient) -> CollectorResult:
        jobs_by_id: dict[str, RawJob] = {}
        errors: list[str] = []

        async def _fetch_query(term: str) -> tuple[Any | None, str | None]:
            params: dict[str, str | int] = {"per_page": 50 if not term else self.per_page}
            if term:
                params["search"] = term
            return await get_json_safe(client, self.API_URL, params=params, timeout=15.0)

        results = await asyncio.gather(*(_fetch_query(q) for q in self.city_searches))
        for payload, err in results:
            if err:
                errors.append(err)
                continue
            if not isinstance(payload, list):
                continue
            for item in payload:
                if not isinstance(item, dict):
                    continue
                raw = _parse_qaji_item(item)
                if raw is not None and raw.external_id not in jobs_by_id:
                    jobs_by_id[raw.external_id] = raw

        # Also collect recent public daily free job pages (include direct HR emails).
        if self.max_free_daily_pages > 0:
            try:
                tg_resp = await client.get(self.TG_CHANNEL_URL, timeout=12.0, follow_redirects=True)
                if tg_resp.status_code == 200:
                    tg_soup = BeautifulSoup(tg_resp.text, "html.parser")
                    daily_urls: list[str] = []
                    for anchor in tg_soup.find_all("a", href=True):
                        href = str(anchor["href"]).strip().rstrip("/")
                        if "/daily-qa-jobs/free-qa-jobs-" in href and href.count("/") == 4:
                            if href not in daily_urls:
                                daily_urls.append(href)
                    for page_url in daily_urls[-self.max_free_daily_pages :]:
                        try:
                            page_resp = await client.get(page_url, timeout=12.0, follow_redirects=True)
                            if page_resp.status_code == 200:
                                for raw in _parse_free_daily_page(page_url, page_resp.text):
                                    if raw.external_id not in jobs_by_id:
                                        jobs_by_id[raw.external_id] = raw
                        except httpx.HTTPError:
                            continue
            except httpx.HTTPError as exc:
                errors.append(str(exc))

        err_msg = "; ".join(errors) if (errors and not jobs_by_id) else None
        return CollectorResult(source=self.name, jobs=list(jobs_by_id.values()), error=err_msg)
