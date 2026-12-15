"""Excel (.xlsx), CSV, and Telegram HTML digest report generators."""

from __future__ import annotations

from collections import defaultdict
import csv
from datetime import datetime
import html
from pathlib import Path
import re
from typing import Iterable
from xml.sax.saxutils import escape as xml_escape
import zipfile

from qa_job_hunter.config import resolve_timezone
from qa_job_hunter.contact_extractor import select_company_apply_url
from qa_job_hunter.models import JobCategory, JobListing
from qa_job_hunter.pitch_builder import (
    CandidateProfile,
    build_email_content,
    build_job_inline_keyboard,
)
from qa_job_hunter.telegram_client import TelegramMessage

REPORT_HEADERS = [
    "Status",
    "Category",
    "Title",
    "Company",
    "Location",
    "Country",
    "Work Mode",
    "Employment Type",
    "Visa Sponsored",
    "Experience",
    "Exp Match",
    "HR Email(s)",
    "HR Phone(s)",
    "HR / Recruiter Name",
    "Skills",
    "Salary",
    "Posted At",
    "Source",
    "Apply URL",
    "First Seen",
]

TELEGRAM_MESSAGE_LIMIT = 3800


def _job_to_row(job: JobListing) -> list[str]:
    return [
        "NEW" if job.is_new else "Seen",
        job.category.value,
        job.title,
        job.company,
        job.location or "Unspecified",
        job.country or "Unspecified",
        job.work_mode,
        job.employment_type,
        "Yes" if job.visa_sponsored else "No / Not stated",
        job.experience_text or "Not specified",
        job.experience_match,
        ", ".join(job.hr_emails) if job.hr_emails else "Not publicly listed",
        ", ".join(job.hr_phones) if job.hr_phones else "Not publicly listed",
        job.hr_name or "Not listed",
        ", ".join(job.skills[:8]),
        job.salary or "Not disclosed",
        job.posted_at or "",
        job.source,
        select_company_apply_url(job.apply_url, job.source_url)
        or (
            "Apply via HR Contact above"
            if job.has_hr_contact
            else "Company careers link not found"
        ),
        job.first_seen_at,
    ]


def export_csv_report(jobs: list[JobListing], output_path: Path) -> Path:
    """Write all matching jobs to a UTF-8 BOM CSV file compatible with Excel."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(REPORT_HEADERS)
        for job in jobs:
            writer.writerow(_job_to_row(job))
    return output_path


def _col_letter(idx: int) -> str:
    result = ""
    while idx > 0:
        idx, rem = divmod(idx - 1, 26)
        result = chr(65 + rem) + result
    return result


def _write_minimal_xlsx(sheets: list[tuple[str, list[list[str]]]], output_path: Path) -> Path:
    """Write a valid multi-sheet .xlsx workbook using stdlib zipfile + XML fallback."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        overrides = "".join(
            f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(1, len(sheets) + 1)
        )
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            f"{overrides}</Types>",
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="xl/workbook.xml"/>'
            "</Relationships>",
        )
        sheet_tags = "".join(
            f'<sheet name="{xml_escape(name[:31])}" sheetId="{i}" r:id="rId{i}"/>'
            for i, (name, _) in enumerate(sheets, start=1)
        )
        zf.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f"<sheets>{sheet_tags}</sheets></workbook>",
        )
        rel_tags = "".join(
            f'<Relationship Id="rId{i}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{i}.xml"/>'
            for i in range(1, len(sheets) + 1)
        )
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f"{rel_tags}</Relationships>",
        )
        for i, (_, rows) in enumerate(sheets, start=1):
            row_xml_parts: list[str] = []
            for r_idx, row in enumerate(rows, start=1):
                cells = []
                for c_idx, val in enumerate(row, start=1):
                    ref = f"{_col_letter(c_idx)}{r_idx}"
                    safe = xml_escape(str(val or ""))
                    cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{safe}</t></is></c>')
                row_xml_parts.append(f'<row r="{r_idx}">{"".join(cells)}</row>')
            zf.writestr(
                f"xl/worksheets/sheet{i}.xml",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                f"<sheetData>{''.join(row_xml_parts)}</sheetData></worksheet>",
            )
    return output_path


def _build_sheet_datasets(
    jobs: list[JobListing],
    generated_at: str,
    total_raw_fetched: int,
    exp_window: str = "3-5",
) -> list[tuple[str, list[list[str]]]]:
    with_contacts = [j for j in jobs if j.has_hr_contact]
    freelance_jobs = [j for j in jobs if j.category == JobCategory.FREELANCE]
    visa_onsite = [j for j in jobs if j.category == JobCategory.VISA_ONSITE]
    remote_jobs = [j for j in jobs if j.category == JobCategory.REMOTE]
    india_jobs = [j for j in jobs if j.category == JobCategory.INDIA]
    new_count = sum(1 for j in jobs if j.is_new)

    summary_rows = [
        [f"QA Automation Job Hunter ({exp_window} Years)", "Daily Report"],
        ["Generated At", generated_at],
        ["Total Raw Jobs Scanned", str(total_raw_fetched)],
        ["Total Matching QA Jobs in Report", str(len(jobs))],
        ["Newly Discovered Today", str(new_count)],
        ["Freelance / Contract", str(len(freelance_jobs))],
        ["Visa Sponsored Foreign Onsite", str(len(visa_onsite))],
        ["Remote Jobs", str(len(remote_jobs))],
        ["India Jobs", str(len(india_jobs))],
        ["Jobs With Direct HR Email or Phone", str(len(with_contacts))],
        [
            "Note on HR Contacts",
            "Emails and phone numbers are extracted when publicly listed in job posts or linked career pages.",
        ],
    ]

    def to_table(items: list[JobListing]) -> list[list[str]]:
        return [REPORT_HEADERS, *(_job_to_row(j) for j in items)]

    return [
        ("Summary", summary_rows),
        ("With HR Contacts", to_table(with_contacts)),
        ("Freelance Contract", to_table(freelance_jobs)),
        ("Visa Sponsored Onsite", to_table(visa_onsite)),
        ("Remote Jobs", to_table(remote_jobs)),
        ("India Jobs", to_table(india_jobs)),
        ("All Jobs", to_table(jobs)),
    ]


def export_excel_report(
    jobs: list[JobListing],
    output_path: Path,
    *,
    generated_at: str,
    total_raw_fetched: int = 0,
    exp_window: str = "3-5",
) -> Path:
    """Create a multi-tab Excel (.xlsx) workbook grouped by category and HR contacts."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    datasets = _build_sheet_datasets(jobs, generated_at, total_raw_fetched, exp_window=exp_window)

    try:
        import openpyxl
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError:
        return _write_minimal_xlsx(datasets, output_path)

    wb = openpyxl.Workbook()
    default_sheet = wb.active
    assert default_sheet is not None
    wb.remove(default_sheet)

    header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF", size=11)
    bold_font = Font(bold=True, size=11)

    for sheet_name, rows in datasets:
        ws = wb.create_sheet(title=sheet_name[:31])
        for row in rows:
            ws.append(row)

        if sheet_name == "Summary":
            ws.column_dimensions["A"].width = 36
            ws.column_dimensions["B"].width = 70
            for r_idx in range(1, ws.max_row + 1):
                ws.cell(row=r_idx, column=1).font = bold_font
                ws.cell(row=r_idx, column=2).alignment = Alignment(wrap_text=True)
            continue

        ws.freeze_panes = "A2"
        for c_idx in range(1, len(REPORT_HEADERS) + 1):
            cell = ws.cell(row=1, column=c_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")

        url_col_idx = REPORT_HEADERS.index("Apply URL") + 1
        for r_idx in range(2, ws.max_row + 1):
            url_cell = ws.cell(row=r_idx, column=url_col_idx)
            url_val = str(url_cell.value or "")
            if url_val.startswith(("http://", "https://")):
                url_cell.hyperlink = url_val
                url_cell.font = Font(color="0563C1", underline="single")

        for c_idx in range(1, len(REPORT_HEADERS) + 1):
            col_letter = get_column_letter(c_idx)
            max_len = max(
                (len(str(ws.cell(row=r, column=c_idx).value or "")) for r in range(1, min(ws.max_row + 1, 60))),
                default=12,
            )
            ws.column_dimensions[col_letter].width = max(12, min(max_len + 3, 45))

    wb.save(output_path)
    return output_path


def _shorten_description(raw_text: str, max_chars: int = 300) -> str:
    """Condense clean job description text into a readable Telegram snippet."""
    cleaned = re.sub(r"\s+", " ", (raw_text or "")).strip()
    if not cleaned:
        return "See job link for full details."
    if len(cleaned) <= max_chars:
        return cleaned
    cutoff = cleaned[:max_chars].rsplit(" ", 1)[0]
    return f"{cutoff}..."


def _format_job_card_html(
    index: int,
    job: JobListing,
    exp_window: str = "3-5",
) -> str:
    title = html.escape(job.title)
    company = html.escape(job.company or "Company")
    location = html.escape(job.location or job.country or "Unspecified")
    exp = html.escape(job.experience_text or f"{exp_window} yrs / Unspecified")
    skills = html.escape(", ".join(job.skills[:5]))
    desc_snippet = html.escape(_shorten_description(job.description, max_chars=280))
    hr_mail = html.escape(", ".join(job.hr_emails[:2])) if job.hr_emails else "Not publicly listed"
    hr_phone = html.escape(", ".join(job.hr_phones[:2])) if job.hr_phones else "Not publicly listed"
    company_url = select_company_apply_url(job.apply_url, job.source_url)
    apply_url = html.escape(company_url, quote=True)

    type_badge = f"{html.escape(job.employment_type)} • {html.escape(job.work_mode)}"
    lines = [
        f"<b>{index}. Job Title:</b> {title} — <i>{company}</i>",
        f"   📌 <b>Type:</b> {type_badge} | 🎯 <b>Exp:</b> {exp}",
        f"   📍 <b>Location:</b> {location}",
    ]
    if job.visa_sponsored:
        lines.append("   🛂 <b>Visa Sponsorship / Relocation Available</b>")
    if job.salary:
        lines.append(f"   💰 <b>Salary:</b> {html.escape(job.salary)}")
    if skills:
        lines.append(f"   🛠 <b>Skills:</b> {skills}")
    if job.hr_name:
        lines.append(f"   👤 <b>HR / Recruiter:</b> {html.escape(job.hr_name)}")
    lines.append(f"   📞 <b>HR No:</b> {hr_phone}")
    lines.append(f"   📧 <b>HR Mail:</b> {hr_mail}")
    lines.append(f"   📝 <b>Description:</b> {desc_snippet}")

    if apply_url:
        if job.source in {"QAJobsIndia", "QAJobsIndia-Free"}:
            lines.append(f'   🔗 <a href="{apply_url}">Apply on Company Careers</a> (Verified Company Site)')
        else:
            is_hidden = job.source.startswith(
                ("Greenhouse:", "Lever:", "Ashby:", "Workable:", "SmartRecruiters:", "Recruitee:")
            ) or job.source == "HN-WhoIsHiring"
            source_badge = f"{html.escape(job.source)} • Hidden Direct ATS" if is_hidden else html.escape(job.source)
            lines.append(f'   🔗 <a href="{apply_url}">Apply / View Full Job</a> ({source_badge})')
    elif job.has_hr_contact:
        lines.append("   ✉️ <i>Apply directly via HR Mail / HR No above</i>")
    else:
        lines.append("   ⚠️ <i>Company careers apply link not found</i>")
    return "\n".join(lines)


def _format_email_preview_block(
    job: JobListing,
    profile: CandidateProfile,
    max_body_chars: int = 1200,
) -> str:
    """Format a Telegram copyable code block containing the tailored email draft for this job."""
    subject, body = build_email_content(job, profile)
    safe_body = body if len(body) <= max_body_chars else body[:max_body_chars].rstrip() + "..."
    email_text = f"Subject: {subject}\n\n{safe_body}"
    return (
        '✉️ <b>Tailored Email Content (tap Copy on box):</b>\n'
        '<pre><code class="language-text">'
        f"{html.escape(email_text)}"
        "</code></pre>"
    )


def format_hr_card_with_preview(
    index: int,
    job: JobListing,
    *,
    exp_window: str,
    profile: CandidateProfile,
    hr_header: str = "",
) -> str:
    """Combine a job card and its copyable tailored email draft within Telegram length limits."""
    card = _format_job_card_html(index, job, exp_window=exp_window)
    prefix = f"👤 <b>HR Contact:</b> {html.escape(hr_header)}\n\n" if hr_header else ""
    preview = _format_email_preview_block(job, profile)
    full_text = f"{prefix}{card}\n\n{preview}"
    if len(full_text) <= TELEGRAM_MESSAGE_LIMIT:
        return full_text
    # Shrink preview body if needed so the closing code/pre tags are never sliced off.
    tighter_preview = _format_email_preview_block(job, profile, max_body_chars=500)
    tighter_text = f"{prefix}{card}\n\n{tighter_preview}"
    if len(tighter_text) <= TELEGRAM_MESSAGE_LIMIT:
        return tighter_text
    return f"{prefix}{card}"[:TELEGRAM_MESSAGE_LIMIT]


def split_telegram_messages(blocks: Iterable[str], max_len: int = TELEGRAM_MESSAGE_LIMIT) -> list[str]:
    """Chunk formatted HTML blocks cleanly below Telegram's 4096-char message limit."""
    messages: list[str] = []
    current = ""

    for block in blocks:
        candidate = f"{current}\n\n{block}" if current else block
        if len(candidate) <= max_len:
            current = candidate
            continue

        if current:
            messages.append(current)
            current = ""

        if len(block) <= max_len:
            current = block
        else:
            # Split an oversized block along line boundaries.
            chunk_lines: list[str] = []
            chunk_len = 0
            for line in block.splitlines():
                if chunk_len + len(line) + 1 > max_len and chunk_lines:
                    messages.append("\n".join(chunk_lines))
                    chunk_lines = [line]
                    chunk_len = len(line)
                else:
                    chunk_lines.append(line)
                    chunk_len += len(line) + 1
            if chunk_lines:
                current = "\n".join(chunk_lines)

    if current:
        messages.append(current)
    return messages


def _group_jobs_by_hr(jobs: list[JobListing]) -> list[tuple[str, list[JobListing]]]:
    """Group jobs that expose direct HR email/phone by primary HR contact."""
    grouped: dict[str, list[JobListing]] = defaultdict(list)
    for job in jobs:
        if not job.has_hr_contact:
            continue
        primary_mail = job.hr_emails[0] if job.hr_emails else "No email listed"
        primary_phone = job.hr_phones[0] if job.hr_phones else "No phone listed"
        name_prefix = f"{job.hr_name} | " if job.hr_name else ""
        key = f"{name_prefix}📧 {primary_mail} | 📞 {primary_phone}"
        grouped[key].append(job)
    return list(grouped.items())


def format_telegram_digest(
    jobs: list[JobListing],
    *,
    total_raw_fetched: int,
    new_only_count: int,
    timezone_name: str = "Asia/Kolkata",
    max_per_category: int = 15,
    heading: str = "Daily QA Automation Job Report (3-5 Years)",
    exp_window: str = "3-5",
    include_excel_note: bool = False,
) -> list[str]:
    """Build formatted Telegram HTML messages grouped HR-wise and by job track."""
    now_local = datetime.now(tz=resolve_timezone(timezone_name)).strftime("%d %b %Y, %I:%M %p %Z")
    freelance_jobs = [j for j in jobs if j.category == JobCategory.FREELANCE]
    visa_jobs = [j for j in jobs if j.category == JobCategory.VISA_ONSITE]
    remote_jobs = [j for j in jobs if j.category == JobCategory.REMOTE]
    india_jobs = [j for j in jobs if j.category == JobCategory.INDIA]
    contact_jobs = [j for j in jobs if j.has_hr_contact]

    header = "\n".join(
        [
            f"🤖 <b>{html.escape(heading)}</b>",
            f"🗓 {html.escape(now_local)}",
            f"🔍 Scanned: <b>{total_raw_fetched}</b> | Matched: <b>{len(jobs)}</b> | New today: <b>{new_only_count}</b>",
            (
                f"💼 Freelance: <b>{len(freelance_jobs)}</b> | ✈️ Visa Onsite: <b>{len(visa_jobs)}</b> | "
                f"🌍 Remote: <b>{len(remote_jobs)}</b> | 🇮🇳 India: <b>{len(india_jobs)}</b>"
            ),
            f"📞 Direct HR Contacts Found: <b>{len(contact_jobs)}</b>",
        ]
    )

    blocks: list[str] = [header]

    hr_groups = _group_jobs_by_hr(jobs)
    if hr_groups:
        blocks.append(f"📇 <b>HR-WISE JOBS WITH DIRECT CONTACTS ({len(contact_jobs)} jobs)</b>")
        for hr_label, hr_job_list in hr_groups:
            group_lines = [f"👤 <b>HR Contact:</b> {html.escape(hr_label)}"]
            for idx, job in enumerate(hr_job_list, start=1):
                group_lines.append(_format_job_card_html(idx, job, exp_window=exp_window))
            blocks.append("\n\n".join(group_lines))

    sections = [
        ("💼 <b>FREELANCE / CONTRACT QA AUTOMATION</b>", freelance_jobs),
        ("✈️ <b>FOREIGN ONSITE + VISA SPONSORSHIP</b>", visa_jobs),
        ("🌍 <b>REMOTE QA AUTOMATION</b>", remote_jobs),
        ("🇮🇳 <b>INDIA QA AUTOMATION</b>", india_jobs),
    ]

    for section_title, section_jobs in sections:
        if not section_jobs:
            blocks.append(f"{section_title}\n<i>No matching openings in this batch.</i>")
            continue
        blocks.append(f"{section_title} (showing {min(len(section_jobs), max_per_category)} of {len(section_jobs)})")
        for idx, job in enumerate(section_jobs[:max_per_category], start=1):
            blocks.append(_format_job_card_html(idx, job, exp_window=exp_window))

    if not jobs:
        blocks.append(f"No new matching QA Automation ({exp_window} yrs) jobs were found in this run.")
    elif include_excel_note:
        blocks.append("📎 <i>Excel (.xlsx) report attached below.</i>")

    return split_telegram_messages(blocks)


def format_telegram_payloads(
    jobs: list[JobListing],
    *,
    profile: CandidateProfile,
    total_raw_fetched: int,
    new_only_count: int,
    timezone_name: str = "Asia/Kolkata",
    max_per_category: int = 15,
    heading: str = "Daily QA Automation Job Report (3-5 Years)",
    exp_window: str = "3-5",
    include_excel_note: bool = False,
) -> list[TelegramMessage]:
    """Build Telegram messages with per-job Gmail & WhatsApp inline action buttons."""
    now_local = datetime.now(tz=resolve_timezone(timezone_name)).strftime("%d %b %Y, %I:%M %p %Z")
    freelance_jobs = [j for j in jobs if j.category == JobCategory.FREELANCE]
    visa_jobs = [j for j in jobs if j.category == JobCategory.VISA_ONSITE]
    remote_jobs = [j for j in jobs if j.category == JobCategory.REMOTE]
    india_jobs = [j for j in jobs if j.category == JobCategory.INDIA]
    contact_jobs = [j for j in jobs if j.has_hr_contact]

    header = "\n".join(
        [
            f"🤖 <b>{html.escape(heading)}</b>",
            f"🗓 {html.escape(now_local)}",
            f"🔍 Scanned: <b>{total_raw_fetched}</b> | Matched: <b>{len(jobs)}</b> | New today: <b>{new_only_count}</b>",
            (
                f"💼 Freelance: <b>{len(freelance_jobs)}</b> | ✈️ Visa Onsite: <b>{len(visa_jobs)}</b> | "
                f"🌍 Remote: <b>{len(remote_jobs)}</b> | 🇮🇳 India: <b>{len(india_jobs)}</b>"
            ),
            f"📞 Direct HR Contacts Found: <b>{len(contact_jobs)}</b>",
        ]
    )

    payloads: list[TelegramMessage] = [TelegramMessage(text=header)]

    hr_groups = _group_jobs_by_hr(jobs)
    shown_keys: set[str] = set()
    if hr_groups:
        payloads.append(
            TelegramMessage(
                text=(
                    f"📇 <b>HR-WISE JOBS WITH DIRECT CONTACTS ({len(contact_jobs)} jobs)</b>\n"
                    "<i>Tap <b>Copy</b> on the email box or use <b>✉️ Send Gmail</b> / <b>💬 Send WhatsApp</b> below.</i>"
                )
            )
        )
        card_count = 0
        for hr_label, hr_job_list in hr_groups:
            for idx, job in enumerate(hr_job_list, start=1):
                if card_count < 15 and job.dedup_key not in shown_keys:
                    card_text = format_hr_card_with_preview(
                        idx,
                        job,
                        exp_window=exp_window,
                        profile=profile,
                        hr_header=hr_label,
                    )
                    payloads.append(
                        TelegramMessage(
                            text=card_text,
                            inline_keyboard=build_job_inline_keyboard(job, profile),
                        )
                    )
                    shown_keys.add(job.dedup_key)
                    card_count += 1

    text_blocks: list[str] = []
    sections = [
        ("💼 <b>FREELANCE / CONTRACT QA</b>", [j for j in freelance_jobs if j.dedup_key not in shown_keys]),
        ("✈️ <b>FOREIGN ONSITE + VISA SPONSORSHIP</b>", [j for j in visa_jobs if j.dedup_key not in shown_keys]),
        ("🌍 <b>REMOTE QA</b>", [j for j in remote_jobs if j.dedup_key not in shown_keys]),
        ("🇮🇳 <b>INDIA QA</b>", [j for j in india_jobs if j.dedup_key not in shown_keys]),
    ]
    for section_title, section_jobs in sections:
        if not section_jobs:
            continue
        text_blocks.append(
            f"{section_title} ({min(len(section_jobs), max_per_category)} of {len(section_jobs)})"
        )
        for idx, job in enumerate(section_jobs[:max_per_category], start=1):
            shown_keys.add(job.dedup_key)
            card_html = _format_job_card_html(idx, job, exp_window=exp_window)
            subj, body = build_email_content(job, profile)
            compact_draft = f"Subject: {subj}\n\n{body}"
            if len(compact_draft) > 1200:
                compact_draft = compact_draft[:1200].rstrip() + "..."
            card_html += (
                "\n<blockquote expandable>"
                '<pre><code class="language-text">'
                f"{html.escape(compact_draft)}"
                "</code></pre></blockquote>"
            )
            text_blocks.append(card_html)

    if not jobs:
        text_blocks.append(f"No new matching QA Automation ({exp_window} yrs) jobs were found in this run.")
    elif include_excel_note:
        text_blocks.append("📎 <i>Excel (.xlsx) report attached below.</i>")

    for chunk in split_telegram_messages(text_blocks):
        payloads.append(TelegramMessage(text=chunk))

    return payloads
