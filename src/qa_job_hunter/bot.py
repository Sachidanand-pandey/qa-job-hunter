"""Interactive 24/7 Telegram bot with built-in daily report scheduler."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import html
import logging
from typing import Any

import httpx

from qa_job_hunter.collectors.base import DEFAULT_HEADERS
from qa_job_hunter.config import AppConfig, load_config, resolve_timezone
from qa_job_hunter.contact_extractor import select_company_apply_url
from qa_job_hunter.filters import DEFAULT_TARGET_CITIES
from qa_job_hunter.models import JobCategory
from qa_job_hunter.pipeline import run_pipeline
from qa_job_hunter.pitch_builder import build_job_inline_keyboard
from qa_job_hunter.reports import (
    _format_job_card_html,
    export_csv_report,
    export_excel_report,
    format_hr_card_with_preview,
    split_telegram_messages,
)
from qa_job_hunter.storage import JobStorage
from qa_job_hunter.telegram_client import TelegramBotClient, TelegramMessage

logger = logging.getLogger(__name__)

BOT_COMMANDS = [
    ("start", "Welcome & setup status"),
    ("run", "Fetch latest QA Automation (3-5 yrs) jobs now"),
    ("today", "Show jobs discovered today"),
    ("freelance", "Show Freelance / Contract QA Automation jobs"),
    ("visa", "Show Foreign Onsite jobs with Visa Sponsorship"),
    ("remote", "Show Remote QA Automation jobs"),
    ("india", "Show India QA Automation jobs"),
    ("ncr", "Show Gurgaon, Noida, Delhi NCR & Mohali jobs"),
    ("city", "Filter jobs by city (e.g. /city mohali)"),
    ("contacts", "Show jobs with HR phone or email"),
    ("export", "Send full Excel & CSV report file"),
    ("stats", "Show database & collector statistics"),
    ("help", "List available commands"),
]


class QATelegramBot:
    """Long-polling Telegram bot serving interactive job queries and daily reports."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.client_api = TelegramBotClient(config.telegram_bot_token)
        self.storage = JobStorage(config.db_path)
        self._last_scheduled_date: str | None = None
        self._run_lock = asyncio.Lock()

    def _is_authorized(self, chat_id: str) -> bool:
        if not self.config.telegram_chat_ids:
            return True
        return chat_id in self.config.telegram_chat_ids

    async def handle_command(
        self,
        http: httpx.AsyncClient,
        chat_id: str,
        text: str,
    ) -> None:
        cmd = text.strip().split()[0].split("@")[0].lower()

        exp_window = f"{self.config.min_experience_years}–{self.config.max_experience_years}"
        if cmd == "/start":
            configured = self._is_authorized(chat_id) and bool(self.config.telegram_chat_ids)
            status_note = (
                "✅ Your chat ID is configured for daily reports."
                if configured
                else f"ℹ️ Add <code>TELEGRAM_CHAT_ID={html.escape(chat_id)}</code> to your <code>.env</code> file to enable scheduled daily reports."
            )
            msg = (
                f"🤖 <b>QA Automation Job Hunter ({exp_window} Years)</b>\n\n"
                "Tracks <b>Freelance / Contract</b>, <b>India</b>, <b>Remote</b>, and "
                "<b>Foreign Onsite + Visa Sponsorship</b> QA Automation / SDET openings "
                "with HR emails, phone numbers & job descriptions.\n\n"
                f"{status_note}\n\n"
                "Use /run to fetch live jobs right now, or /help for all commands."
            )
            await self.client_api.send_message(http, chat_id, msg)
            return

        if not self._is_authorized(chat_id):
            await self.client_api.send_message(
                http,
                chat_id,
                f"⛔ Unauthorized chat ID (<code>{html.escape(chat_id)}</code>).",
            )
            return

        if cmd == "/help":
            lines = ["📋 <b>Available Commands</b>\n"]
            for name, desc in BOT_COMMANDS:
                lines.append(f"/{name} — {html.escape(desc)}")
            await self.client_api.send_message(http, chat_id, "\n".join(lines))
            return

        if cmd == "/run":
            if self._run_lock.locked():
                await self.client_api.send_message(http, chat_id, "⏳ A job scan is already running...")
                return
            await self.client_api.send_message(
                http,
                chat_id,
                f"🔍 Scanning free job boards, ATS pages & visa feeds for QA Automation ({exp_window} yrs)...",
            )
            async with self._run_lock:
                res = await run_pipeline(self.config, send_telegram=False, include_seen_in_report=False)
            if not res.report_jobs:
                await self.client_api.send_message(
                    http,
                    chat_id,
                    "✅ Scan complete — no new unseen QA jobs since the last run (existing jobs were not repeated).\n"
                    "Use /ncr, /india, /remote, /visa, /freelance, /contacts, or /export to view fresh stored jobs.",
                )
                return
            await self.client_api.send_payloads(http, chat_id, res.telegram_payloads)
            if self.config.send_excel_in_telegram and res.excel_path:
                await self.client_api.send_document(
                    http,
                    chat_id,
                    res.excel_path,
                    caption=f"📊 QA Automation Jobs Report ({len(res.report_jobs)} jobs)",
                )
            return

        if cmd == "/today":
            today_utc = datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT00:00:00Z")
            jobs = self._filter_actionable(
                self.storage.get_jobs(
                    since_iso=today_utc,
                    max_age_days=self.config.max_job_age_days,
                    limit=60,
                ),
                limit=25,
            )
            await self._send_job_list(http, chat_id, "🗓 <b>Jobs Discovered Today</b>", jobs)
            return

        if cmd == "/freelance":
            jobs = self._filter_actionable(
                self.storage.get_jobs(
                    category=JobCategory.FREELANCE,
                    max_age_days=self.config.max_job_age_days,
                    limit=60,
                ),
                limit=20,
            )
            await self._send_job_list(http, chat_id, "💼 <b>Freelance / Contract QA Automation Jobs</b>", jobs)
            return

        if cmd == "/visa":
            jobs = self._filter_actionable(
                self.storage.get_jobs(
                    category=JobCategory.VISA_ONSITE,
                    max_age_days=self.config.max_job_age_days,
                    limit=60,
                ),
                limit=20,
            )
            await self._send_job_list(http, chat_id, "✈️ <b>Visa-Sponsored Foreign Onsite Jobs</b>", jobs)
            return

        if cmd == "/remote":
            jobs = self._filter_actionable(
                self.storage.get_jobs(
                    category=JobCategory.REMOTE,
                    max_age_days=self.config.max_job_age_days,
                    limit=60,
                ),
                limit=20,
            )
            await self._send_job_list(http, chat_id, "🌍 <b>Remote QA Automation Jobs</b>", jobs)
            return

        if cmd == "/india":
            jobs = self._filter_actionable(
                self.storage.get_jobs(
                    category=JobCategory.INDIA,
                    max_age_days=self.config.max_job_age_days,
                    limit=60,
                ),
                limit=20,
            )
            await self._send_job_list(http, chat_id, "🇮🇳 <b>India QA Automation Jobs</b>", jobs)
            return

        if cmd == "/ncr":
            jobs = self._filter_actionable(
                self.storage.get_jobs(
                    cities=list(DEFAULT_TARGET_CITIES),
                    max_age_days=self.config.max_job_age_days,
                    limit=80,
                ),
                limit=30,
            )
            await self._send_job_list(
                http,
                chat_id,
                "📍 <b>Gurgaon, Noida, Delhi NCR &amp; Mohali QA Jobs</b>",
                jobs,
                max_items=20,
            )
            return

        if cmd == "/city":
            raw_arg = text.strip().split(maxsplit=1)[1] if len(text.strip().split(maxsplit=1)) > 1 else ""
            cities = [c.strip() for c in raw_arg.split(",") if c.strip()] if "," in raw_arg else (
                [raw_arg.strip()] if raw_arg.strip() else list(DEFAULT_TARGET_CITIES)
            )
            label = ", ".join(c.title() for c in cities)
            jobs = self._filter_actionable(
                self.storage.get_jobs(
                    cities=cities,
                    max_age_days=self.config.max_job_age_days,
                    limit=80,
                ),
                limit=30,
            )
            await self._send_job_list(
                http,
                chat_id,
                f"📍 <b>QA Jobs — {html.escape(label)}</b>",
                jobs,
                max_items=20,
            )
            return

        if cmd == "/contacts":
            jobs = self.storage.get_jobs(
                only_with_contacts=True,
                max_age_days=self.config.max_job_age_days,
                limit=20,
            )
            await self._send_job_list(http, chat_id, "📞 <b>Jobs With Direct HR Email or Phone</b>", jobs)
            return

        if cmd == "/export":
            jobs = self._filter_actionable(
                self.storage.get_jobs(max_age_days=self.config.max_job_age_days, limit=500),
                limit=500,
            )
            if not jobs:
                await self.client_api.send_message(
                    http, chat_id, "No saved jobs yet. Send /run to fetch jobs first."
                )
                return
            stamp = datetime.now(tz=resolve_timezone(self.config.timezone)).strftime("%Y-%m-%d_%H%M")
            excel_path = self.config.reports_dir / f"qa_export_{stamp}.xlsx"
            csv_path = self.config.reports_dir / f"qa_export_{stamp}.csv"
            export_excel_report(jobs, excel_path, generated_at=stamp)
            export_csv_report(jobs, csv_path)
            await self.client_api.send_document(
                http, chat_id, excel_path, caption=f"📊 Excel Export ({len(jobs)} jobs)"
            )
            await self.client_api.send_document(
                http, chat_id, csv_path, caption=f"📄 CSV Export ({len(jobs)} jobs)"
            )
            return

        if cmd == "/stats":
            stats = self.storage.get_stats()
            by_cat = stats["by_category"]
            last = stats["last_run"]
            lines = [
                "📊 <b>QA Job Hunter Database Stats</b>",
                f"• Total tracked jobs: <b>{stats['total_jobs']}</b>",
                f"• Freelance / Contract: <b>{by_cat.get(JobCategory.FREELANCE.value, 0)}</b>",
                f"• Visa Sponsored Onsite: <b>{by_cat.get(JobCategory.VISA_ONSITE.value, 0)}</b>",
                f"• Remote: <b>{by_cat.get(JobCategory.REMOTE.value, 0)}</b>",
                f"• India: <b>{by_cat.get(JobCategory.INDIA.value, 0)}</b>",
                f"• With HR Email: <b>{stats['with_email']}</b>",
                f"• With HR Phone: <b>{stats['with_phone']}</b>",
                f"• With Any HR Contact: <b>{stats['with_any_contact']}</b>",
            ]
            if last:
                lines.append(
                    f"\n🕒 Last scan: {html.escape(str(last['ran_at']))} "
                    f"(Scanned {last['total_raw']}, Matched {last['total_matched']}, New {last['new_jobs']})"
                )
            await self.client_api.send_message(http, chat_id, "\n".join(lines))
            return

        await self.client_api.send_message(http, chat_id, "Unknown command. Send /help to see options.")

    @staticmethod
    def _filter_actionable(jobs: list[Any], *, limit: int) -> list[Any]:
        return [
            j
            for j in jobs
            if j.has_hr_contact or bool(select_company_apply_url(j.apply_url, j.source_url))
        ][:limit]

    async def _send_job_list(
        self,
        http: httpx.AsyncClient,
        chat_id: str,
        header: str,
        jobs: list[Any],
        *,
        max_items: int = 12,
    ) -> None:
        if not jobs:
            await self.client_api.send_message(
                http,
                chat_id,
                f"{header}\n\n<i>No matching jobs stored yet. Send /run to scan now.</i>",
            )
            return
        exp_window = f"{self.config.min_experience_years}-{self.config.max_experience_years}"
        payloads: list[TelegramMessage] = [
            TelegramMessage(text=f"{header} ({len(jobs)} shown)")
        ]
        plain_blocks: list[str] = []
        for idx, job in enumerate(jobs[:max_items], start=1):
            if job.has_hr_contact:
                full_card = format_hr_card_with_preview(
                    idx,
                    job,
                    exp_window=exp_window,
                    profile=self.config.candidate_profile,
                )
                payloads.append(
                    TelegramMessage(
                        text=full_card,
                        inline_keyboard=build_job_inline_keyboard(job, self.config.candidate_profile),
                    )
                )
            else:
                plain_blocks.append(_format_job_card_html(idx, job, exp_window=exp_window))
        for chunk in split_telegram_messages(plain_blocks):
            payloads.append(TelegramMessage(text=chunk))
        await self.client_api.send_payloads(http, chat_id, payloads)

    async def _scheduler_loop(self) -> None:
        tz = resolve_timezone(self.config.timezone)
        target_hhmm = self.config.daily_run_time.strip()
        while True:
            try:
                now = datetime.now(tz=tz)
                today_key = now.strftime("%Y-%m-%d")
                if (
                    now.strftime("%H:%M") == target_hhmm
                    and self._last_scheduled_date != today_key
                    and self.config.telegram_configured
                ):
                    self._last_scheduled_date = today_key
                    logger.info("Running scheduled daily job scan for %s", today_key)
                    async with self._run_lock:
                        await run_pipeline(self.config, send_telegram=True)
            except Exception as exc:
                logger.exception("Scheduled daily run failed: %s", exc)
            await asyncio.sleep(30)

    async def run_forever(self) -> None:
        """Start Telegram command polling and daily scheduler."""
        if not self.config.telegram_bot_token:
            raise RuntimeError("TELEGRAM_BOT_TOKEN is missing in .env")

        async with httpx.AsyncClient(headers=DEFAULT_HEADERS) as http:
            me = await self.client_api.get_me(http)
            await self.client_api.set_my_commands(http, BOT_COMMANDS)
            logger.info("Bot started as @%s", me.get("username"))

            scheduler_task = asyncio.create_task(self._scheduler_loop())
            offset: int | None = None
            try:
                while True:
                    try:
                        updates = await self.client_api.get_updates(http, offset=offset)
                        for upd in updates:
                            offset = upd["update_id"] + 1
                            msg = upd.get("message") or {}
                            text = (msg.get("text") or "").strip()
                            chat_id = str((msg.get("chat") or {}).get("id") or "")
                            if text.startswith("/") and chat_id:
                                await self.handle_command(http, chat_id, text)
                    except httpx.HTTPError as exc:
                        logger.warning("Polling network error: %s", exc)
                        await asyncio.sleep(5)
                    except Exception as exc:
                        logger.exception("Error handling update: %s", exc)
                        await asyncio.sleep(3)
            finally:
                scheduler_task.cancel()


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    config = load_config()
    bot = QATelegramBot(config)
    try:
        asyncio.run(bot.run_forever())
    except KeyboardInterrupt:
        print("\nBot stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
