"""CLI entrypoint for one-shot daily execution (Task Scheduler or manual runs)."""

from __future__ import annotations

import argparse
import asyncio
import logging

from qa_job_hunter.config import load_config
from qa_job_hunter.pipeline import run_pipeline


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Collect QA Automation (3-5 yrs) jobs and send daily Telegram & Excel reports."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run collectors and generate reports without writing to SQLite or sending Telegram.",
    )
    parser.add_argument(
        "--no-telegram",
        action="store_true",
        help="Update SQLite and generate Excel/CSV reports locally without sending Telegram.",
    )
    parser.add_argument(
        "--no-enrich",
        action="store_true",
        help="Skip fetching job application pages for extra HR email/phone extraction.",
    )
    parser.add_argument(
        "--include-seen",
        action="store_true",
        help="Include previously seen active jobs alongside newly discovered jobs in the report.",
    )
    parser.add_argument(
        "--cities",
        type=str,
        default="",
        help="Optional comma-separated city filter for the report (e.g. 'gurgaon,noida,delhi ncr,mohali').",
    )
    parser.add_argument(
        "--max-age-days",
        type=int,
        default=None,
        help="Maximum job posting age in days (default from MAX_JOB_AGE_DAYS=14; 0 disables age limit).",
    )
    parser.add_argument(
        "--export-reports",
        action="store_true",
        help="Write local Excel (.xlsx) and CSV reports to reports/ even when Telegram file upload is disabled.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable debug logging.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    config = load_config()
    if args.max_age_days is not None:
        config.max_job_age_days = max(0, args.max_age_days)
    if not args.dry_run and not args.no_telegram and not config.telegram_configured:
        logging.warning(
            "TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is not set in .env; "
            "reports will be saved locally to %s without sending to Telegram.",
            config.reports_dir,
        )

    city_filters = [c.strip() for c in args.cities.split(",") if c.strip()] or None
    result = asyncio.run(
        run_pipeline(
            config,
            send_telegram=not args.no_telegram,
            include_seen_in_report=args.include_seen,
            enrich_contacts=False if args.no_enrich else None,
            dry_run=args.dry_run,
            city_filters=city_filters,
            export_reports=args.export_reports,
        )
    )

    print(
        f"Done! Scanned={result.total_raw_fetched}, Matched={len(result.matched_jobs)}, "
        f"New={len(result.new_jobs)}, Reported={len(result.report_jobs)}, TelegramSent={result.telegram_sent}"
    )
    if result.excel_path:
        print(f"Excel report : {result.excel_path}")
    if result.csv_path:
        print(f"CSV report   : {result.csv_path}")
    if result.collector_errors:
        print(f"Warnings ({len(result.collector_errors)}): " + "; ".join(result.collector_errors[:5]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
