# QA Automation Job Hunter (3–5 Years) — Free Telegram Reporter

Automated, **100% free** job-tracking project built for **QA Automation / SDET engineers (3–5 years experience)** covering four job tracks:

1. **Freelance / Contract QA Automation**
2. **Foreign Onsite with Visa Sponsorship / Relocation** (Europe, UK, Netherlands, Germany, UAE, Singapore, etc.)
3. **Remote QA Automation** (Worldwide / India Remote)
4. **India Onsite / Hybrid** (Bengaluru, Pune, Hyderabad, Noida/NCR, Chennai, Mumbai, etc.)

It scans free public job APIs & company ATS boards, extracts any publicly posted **HR / Recruiter email, phone number, and name**, stores everything in SQLite (no duplicate alerts across days), and sends **direct Telegram text reports** (grouped **HR-wise** + by job category) showing **Job Title, Location, HR No, HR Mail, Job Description, and Apply Link**—with **1-click `✉️ Send Gmail` and `💬 Send WhatsApp` buttons** tailored from your resume in [candidate_profile.json](config/candidate_profile.json) (without attaching Excel files by default).

---

## Important Reality Check on HR Phone Numbers & Emails

- Many companies and job portals do **not** publish a direct HR mobile number or personal email inside public job listings (for privacy/anti-spam reasons).
- Whenever an email (`hr@...`, `careers@...`, `talent@...`, recruiter email) or phone number (`+91...`, `+49...`, `tel:` links, WhatsApp/HR contact lines) **is** posted in the job description or on the linked public job page, this tool automatically extracts and prioritizes those jobs in the **`With HR Contacts`** Excel tab and Telegram digest.
- Where a posting hides direct contact info, the report marks `Not publicly listed` and includes the direct `Apply URL` instead of guessing or fabricating numbers.

---

## Free Data Sources Included Out of the Box (Zero API Keys Required)

- Matches **3–5 years** QA roles (**QA Automation, SDET, Manual Testing, Software Test Engineer, QA Engineer**) across **Freelance / Contract**, **India (all major cities, states & Pan-India)**, **Remote**, and **Visa-Sponsored Onsite**
- Filters out stale postings older than **`MAX_JOB_AGE_DAYS=14`** (configurable in `.env`) and strictly suppresses repeated/duplicate postings across runs (`run_daily.py`, `/run`, and GitHub Actions)
- Automatically filters out visa-sponsored / EU postings that require non-English/non-Hindi fluency (e.g., mandatory German C1 or Dutch) while keeping English-friendly roles (`SPOKEN_LANGUAGES=english,hindi` in `.env`)
- **Arbeitnow API** & **Landing.jobs API** (EU/international relocation & visa-sponsored roles)
- **Greenhouse, Lever, Ashby, Workable, SmartRecruiters & Recruitee Public ATS Boards** (hidden direct-company career portals including India-hiring boards in `config/sources.json`, tagged `Hidden Direct ATS`)
- **Hacker News Who Is Hiring (Algolia API)** (high-signal hidden founder/team comments often including direct hiring emails)
- **Remotive**, **Jobicy (incl. India geo)**, **RemoteOK**, **Himalayas (incl. India/QA & RSS)**, & **Working Nomads** (Remote QA, Manual, Test Engineer & Freelance roles)
- **Public RSS Feeds** (WeWorkRemotely, Startup.jobs Engineering/Remote, Himalayas RSS) & optional **Public Telegram Job Channels** (`t.me/s/<channel>` configured in `config/sources.json`)
- **QAJobsIndia Public Feed** (`qajobsindia.com` public QA job API & daily free job pages covering Gurgaon/Gurugram, Noida, Delhi NCR, Mohali/Chandigarh & Pan-India)

### Optional Free-Tier API Keys (for Even Broader India / Naukri / LinkedIn / Google Jobs Coverage)
If you want aggregated listings from LinkedIn, Naukri, Indeed, and Google Jobs too, you can optionally paste free-tier keys into `.env`:
- **Adzuna Free Developer API** (`ADZUNA_APP_ID`, `ADZUNA_APP_KEY`) — 250 calls/day across `in`, `gb`, `de`, `nl`, `sg`
- **RapidAPI JSearch Free Tier** (`RAPIDAPI_JSEARCH_KEY`) — aggregates Google for Jobs (LinkedIn/Naukri/Indeed)
- **SerpAPI Free Tier** (`SERPAPI_KEY`) — Google Jobs search

---

## Quick Setup (5 Minutes)

### 1. Create a Free Telegram Bot & Get Your Chat ID
1. Open Telegram and message **`@BotFather`** -> send `/newbot` -> follow prompts -> copy your **`TELEGRAM_BOT_TOKEN`**.
2. Open your new bot and send `/start`, OR message **`@userinfobot`** to get your numeric **`TELEGRAM_CHAT_ID`**.

### 2. Configure `.env`
Copy `.env.example` to `.env`:
```powershell
Copy-Item .env.example .env
```
Edit `.env` and fill in:
```env
TELEGRAM_BOT_TOKEN=123456:ABC-your-token
TELEGRAM_CHAT_ID=987654321
```

### 3. Install Dependencies (Optional Virtual Environment)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

---

## Running the Project

### Option A: One-Shot Daily Report (Manual or Task Scheduler)
Test locally without sending Telegram:
```powershell
python run_daily.py --no-telegram --include-seen
```
Filter a local report to specific cities (keeping full SQLite storage intact):
```powershell
python run_daily.py --no-telegram --include-seen --cities "gurgaon,noida,delhi ncr,mohali" --export-reports
```
Run live and send report + Excel file to Telegram:
```powershell
python run_daily.py
```

Schedule automatically every day at **5:40 AM** on Windows Task Scheduler:
```powershell
.\setup_daily_schedule.ps1 -Time "05:40"
```

### Option B: Interactive 24/7 Telegram Bot
Run the interactive bot (also includes its own daily scheduler at `DAILY_RUN_TIME`):
```powershell
python run_bot.py
```
Available Telegram commands:
- `/run` — Scan all sources live right now & send the full Telegram report
- `/today` — Show jobs discovered today
- `/freelance` — Show Freelance / Contract QA Automation jobs
- `/visa` — Show Foreign Onsite jobs with Visa Sponsorship
- `/remote` — Show Remote QA Automation jobs
- `/india` — Show India QA Automation jobs
- `/ncr` — Show Gurgaon, Noida, Delhi NCR & Mohali QA jobs
- `/city <name>` — Filter stored jobs by city (e.g. `/city mohali` or `/city gurgaon,noida`)
- `/contacts` — Show jobs where HR phone or email was extracted
- `/export` — Download latest `.xlsx` and `.csv` reports in Telegram
- `/stats` — View SQLite database counts and last scan status

---

## Customizing Sources

Edit `config/sources.json` to add or remove:
- Company ATS tokens under `greenhouse_boards`, `lever_boards`, `ashby_boards`
- `rss_feeds`
- Public Telegram QA job channel usernames under `public_telegram_channels` (e.g. `["qajobsindia"]` for public channels viewable at `t.me/s/<username>`)

---

## Running Tests

```powershell
python -m unittest discover -s tests -v
```

---

## Run on GitHub Actions (Manual Button + 5:40 AM IST Daily Schedule)

Workflows are included in `.github/workflows/`:
- `run-jobs.yml` — Runs via **Actions → QA Job Hunter - Run & Send to Telegram → Run workflow** (manual trigger) and on a daily `00:10 UTC` (`05:40 AM IST`) schedule, caching `data/` so seen jobs are deduplicated across runs.
- `tests.yml` — Runs the test suite on pushes and pull requests to `main`.

### GitHub Secrets Required
In your GitHub repository go to **Settings → Secrets and variables → Actions → New repository secret** and add:
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`
*(Optional: `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `RAPIDAPI_JSEARCH_KEY`, `SERPAPI_KEY`)*
