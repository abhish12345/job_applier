# 🚀 Autonomous AI Job Application & Cold Email Suite

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Playwright](https://img.shields.io/badge/Playwright-Automation-2EAD33?logo=playwright&logoColor=white)](https://playwright.dev/)
[![Ollama](https://img.shields.io/badge/Ollama-Local%20LLM-000000)](https://ollama.com/)
[![MongoDB](https://img.shields.io/badge/MongoDB-Persistence-47A248?logo=mongodb&logoColor=white)](https://www.mongodb.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

An intelligent, multi-platform job application and recruitment outreach automation suite powered by **Local LLMs (Ollama)**, **Playwright**, and **MongoDB**. 

It automates the entire application lifecycle across **LinkedIn**, **Wellfound (AngelList)**, **Naukri.com**, **Naukrigulf (UAE/Dubai)**, and **Remote Radar** (Ashby, Greenhouse, Lever startup ATS boards + HN Hiring):
1. **Scraping & Public ATS Ingestion**: Collects posts and job listings with anti-bot evasion across LinkedIn, Wellfound, Naukri, and Naukrigulf, plus zero-login public ATS JSON APIs in Remote Radar (20 Ashby, 6 Greenhouse, 1 Lever + HN Hiring).
2. **Filtering & Clean Backlogs**: Matches candidate keywords, enforces strict experience limits ($\le 3.0$ years), posting freshness (7d Naukri / 30d Wellfound & Naukrigulf), and cleans ineligible/over-experience jobs from MongoDB automatically.
3. **Native Auto-Apply**: Completes application modals on Wellfound, Easy Apply on Naukrigulf, and conversational chatbot questionnaires on Naukri.com with real-time AI pitches, deterministic CTC/skill-experience rules, and quota-exhaustion detection.
4. **AI Screening Question Solver & Audit Log**: Answers open-ended screening questions dynamically using Ollama AI (`screening_qa.json` + domain fallbacks) and logs every Q&A pair to `logs/screening_qa_log.json`.
5. **Email Extraction & CSV Export**: Discovers recruiter/founder email addresses hidden inside job descriptions and postings, and exports external ATS / eligible startup leads to CSV.
6. **DNS & MX Verification**: Validates recipient mail servers in real time to prevent bounces.
7. **Local AI Email Generation**: Crafts spam-free (Score: 0), personalized outreach emails and automated follow-ups via Ollama (`qwen2.5:14b`, `gemma3:27b`).
8. **SMTP Dispatch**: Sends personalized emails with attached PDF resumes and human-like delays.
9. **Deduplication, Cooldown & Dashboard**: MongoDB tracks all past applications, external ATS links, and sent emails across all engines, with a unified CLI pipeline dashboard.

---

## 📌 Architecture & Pipeline Flow

```
                                      ┌────────────────────────┐
                                      │   Target Search Query  │
                                      │ / Role Slugs / Keywords│
                                      └───────────┬────────────┘
                                                  │
                 ┌──────────────────────────┬──────────────────────────┬──────────────────────────┐
                 │                          │                          │                          │
                 ▼                          ▼                          ▼                          ▼
      [ LinkedIn Pipeline ]      [ Wellfound Pipeline ]    [ Naukri & Naukrigulf ]     [ Remote Radar Pipeline ]
     Scrapes recruiter posts    Extracts Apollo GraphQL   Scrapes India + UAE/Dubai   Queries 27 zero-login ATS
     via Playwright session     from Next.js (__NEXT_DATA__) with freshness & exp     boards (Ashby/GH/Lever) + HN
                 └──────────────────────────┴──────────────────────────┴──────────────────────────┘
                                                  │
                                                  ▼
                                      ┌────────────────────────┐
                                      │   Relevance Filter     │
                                      │  Keywords + Max Exp    │
                                      └───────────┬────────────┘
                                                  │
                         ┌────────────────────────┴───────────────────────┐
                         │                                                │
                         ▼                                                ▼
              [ Recruiter Emails Found ]                        [ Native Auto-Apply Flow ]
                         │                                                │
                         ▼                                                ▼
              ┌──────────────────────┐                        ┌────────────────────────┐
              │  DNS MX Verification │                        │  Wellfound Modal /     │
              └──────────┬───────────┘                        │  Naukri Chatbot Form   │
                         │                                    └───────────┬────────────┘
                         ▼                                                │
              ┌──────────────────────┐                                    ▼
              │  Ollama (LLM) Email  │                        ┌────────────────────────┐
              │  Generation & Spam=0 │                        │ Factual Answers (.env) │
              └──────────┬───────────┘                        │ + AI Screening Answers │
                         │                                    │ (Fallback if offline)  │
                         ▼                                    └───────────┬────────────┘
              ┌──────────────────────┐                                    │
              │  SMTP Send + Resume  │                                    │
              └──────────┬───────────┘                                    │
                         │                                                │
                         └────────────────────────┬───────────────────────┘
                                                  │
                                                  ▼
                                      ┌────────────────────────┐
                                      │    MongoDB Storage     │
                                      │  Cooldown: 15–30 Days  │
                                      └────────────────────────┘
```

---

## ✨ Key Highlights

- **Triple Platform Engine**:
  - **LinkedIn Automator**: Scrapes posts under relevant hashtags/queries, extracts recruiter emails, filters non-technical contacts, and handles interleaved AI cold email outreach.
  - **Wellfound Automator**: Accesses live startup listings via Next.js Apollo cache (`__NEXT_DATA__`), filters by experience range (`WF_EXPERIENCE_RANGE`), title relevance, and hard eligibility clauses, submits native modals with AI pitches & dynamic custom question answering, and sends platform-aware cold emails.
  - **Naukri Automator**: Searches global/city job listings, uses multi-tier already-applied detection (search cards, modals, MongoDB), handles 1-click apply + conversational screening chatbots, logs external ATS links, and automatically halts the pipeline if Naukri's daily form-fill limit is exceeded.
- **Smart Wellfound Location, Relocation & Radio Solving**:
  - Automatically prioritizes **"Ready / Willing to relocate"** over *"Currently live in"* toggles and sets location/state/country fields to **`Uttar Pradesh, India`** (`CURRENT_LOCATION`).
  - Uses scoped DOM checks (excluding top navbar `<header>`/`<nav>` links), React `label[for="..."]` radio clicking, and mid-run session recovery (`/login` redirect guard) to prevent false `already_applied` or `closed` statuses.
- **Ground Truth Knowledge Base (`screening_qa.json`)**:
  - Centralized candidate knowledge repository covering **34+ categorized scenarios** (Current/Expected CTC, Notice Period, Buyout, First/Last Name, Primary & Alternate Contact info, LinkedIn/GitHub/Portfolio URLs, Relocation, WFO/Hybrid, Walk-in drives, Cooling periods, PF/Ex-employee status, Service agreements, and Hands-on Tech stack).
  - Both text and numeric formats supported (e.g. returns `"8.50"` when forms ask for LPA in numbers, or `"30"` when asked in days).
- **AI Knowledge-Base Reasoning with 0ms Word-Based Fallback**:
  - **Primary**: Local/Remote LLM (`qwen2.5:14b`, `gemma3:27b`) reasons over the candidate knowledge base context (with startup model warmup) to answer both standard and open-ended custom modal textareas/inputs without hallucinations.
  - **Fallback**: If Ollama is offline, unreachable, or times out, the engine seamlessly routes to instant (0ms) deterministic word-based matching.
- **Interleaved & Platform-Aware AI Email Outreach**:
  - Crafts spam-clean (`score: 0`) outreach emails tailored to the originating platform (`LinkedIn` vs `Wellfound`), verifies recipient MX records, attaches your PDF resume, and applies humanized anti-spam delays (`30s+` jitter).
- **Rolling 24-Hour Quota, Metadata Refresh & External ATS Digest**:
  - Enforces a rolling 24-hour apply cap (`WF_MAX_APPLIES_PER_DAY`) backed by MongoDB, refreshes mutable job metadata on duplicate scrapes, and prints clickable External ATS links at run completion for quick manual follow-up.
- **Local AI (Zero API Cost & Privacy)**: Runs entirely locally or over a private network with Ollama models (`qwen2.5:14b`, `command-r:35b`, `gemma3:27b`).
- **Flexible Pipeline Modes**: Toggle between full live scraping or processing stored MongoDB backlogs with a single flag in `.env`.

---

## 📂 Project Structure

```
├── main.py                     # LinkedIn automation entry point (Interleaved AI + SMTP)
├── config.py                   # Central configuration & .env loader
├── screening_qa.json           # Ground Truth Candidate Knowledge Base & screening rules
├── requirements.txt            # Python dependencies
├── .env.example                # Sample environment configuration template
├── .gitignore                  # Production-grade git ignore (protects cookies, PDFs, .env)
│
├── naukri/                     # Naukri.com automation subsystem
│   ├── main.py                 # Naukri automation orchestrator (auto-halts on quota limit)
│   ├── config.py               # Naukri-specific settings, limits, & candidate profile
│   ├── database/
│   │   └── mongo_handler.py    # Dedicated MongoDB collections (naukri_*)
│   ├── scraper/
│   │   ├── job_scraper.py      # Search page scraper (titles, exp, salary, freshness, applied flag)
│   │   └── auto_apply.py       # 1-click apply + multi-turn chatbot solver (AI + fallback)
│   ├── session/
│   │   ├── session_manager.py  # Session restoration & stealth Chrome launcher
│   │   └── naukri_cookies.json # Saved session cookies (gitignored)
│   └── tools/
│       └── save_session.py     # One-time interactive manual login tool
│
├── wellfound/                  # Wellfound (AngelList) subsystem
│   ├── main.py                 # Wellfound automation entry point (filters, 24h cap, ATS digest)
│   ├── config.py               # Wellfound-specific settings, slugs, exp range, & limits
│   ├── database/
│   │   └── mongo_handler.py    # Wellfound collections handler (wf_*, 24h quota, metadata upsert)
│   ├── scraper/
│   │   ├── job_scraper.py      # Apollo GraphQL cache extraction (__NEXT_DATA__) + redirect guard
│   │   └── auto_apply.py       # Modal auto-apply + React radio/select solver + AI custom Q&A
│   ├── session/
│   │   ├── session_manager.py  # Session restoration & stealth context
│   │   └── wf_cookies.json     # Saved session cookies (gitignored)
│   └── tools/
│       ├── save_session.py     # One-time interactive manual login tool
│       ├── check_actual_applied.py     # Inspect live Wellfound applied applications
│       └── sync_mongo_with_wellfound.py # Sync MongoDB status with live Wellfound dashboard
│
├── scraper/                    # LinkedIn scraping subsystem
│   ├── linkedin_scraper.py     # Feed parser & continuous scroll engine
│   ├── email_extractor.py      # Regex & heuristic email parser
│   └── session_manager.py      # LinkedIn cookies & browser context
│
├── ai/                         # Shared LLM integration
│   ├── ollama_handler.py       # Ollama API client, model warmup, platform-aware prompts & spam scorer
│   └── relevance_filter.py     # Regex & keyword candidate matching
│
├── mailer/                     # Email sending subsystem
│   ├── smtp_handler.py         # Multi-part MIME SMTP mailer with PDF attachment & human delays
│   └── email_verifier.py       # Syntax, disposable email, and DNS MX verifier
│
├── database/                   # Shared MongoDB operations
│   └── mongo_handler.py        # LinkedIn database handler (deduplication & cooldown)
│
├── tools/                      # Shared utility scripts
│   ├── export_cookies.py       # Export session cookies
│   ├── dashboard.py            # Unified LinkedIn + Wellfound + Naukri + Remote Radar funnel
│   ├── export_external_ats.py  # Export Naukri + Wellfound External ATS links to CSV
│   └── follow_up.py            # Polite Day-4 to Day-14 follow-up outreach automator
│
├── remote_radar/               # Worldwide Remote, Contract & Freelance API Radar
│   ├── main.py                 # Direct ATS + HN orchestrator + AI cold email outreach
│   ├── config.py               # Source & filter settings (RR_*)
│   ├── database/
│   │   └── mongo_handler.py    # Dedicated MongoDB collections (rr_*)
│   └── scraper/
│       └── feed_fetcher.py     # Ashby, Greenhouse, Lever & HN Hiring public APIs
│
├── naukrigulf/                 # UAE / Dubai Naukrigulf Pipeline
│   ├── main.py                 # Scrape → Filter → Easy Apply + AI Email → Send
│   ├── config.py               # Naukrigulf settings (NG_*)
│   ├── database/
│   │   └── mongo_handler.py    # Dedicated MongoDB collections (ng_*)
│   ├── scraper/
│   │   ├── job_scraper.py      # Authenticated Chrome search scraper
│   │   └── auto_apply.py       # Easy Apply + Emiratisation/nationality guard
│   ├── session/
│   │   └── session_manager.py  # Naukrigulf cookie loader
│   └── tools/
│       └── save_session.py     # Interactive Naukrigulf login & cookie saver
│
├── utils/
│   └── qa_logger.py            # Shared Q&A audit logger (logs/screening_qa_log.json)
│
├── screening_qa.example.json   # Copy to screening_qa.json and customize your Q&A rules
└── assets/                     # Resumes and documents
    └── README.txt              # Place your PDF resume here (e.g., resume.pdf)
```

---

## 🛠️ Prerequisites

1. **Python 3.10+**
2. **MongoDB**: Running locally at `mongodb://localhost:27017` or via MongoDB Atlas.
3. **Ollama**: Installed and running locally or on a remote GPU server with a supported model:
   ```bash
   ollama pull qwen2.5:14b     # Recommended: Fast & high reasoning for both forms & emails
   # or
   ollama pull command-r:35b    # Best for enterprise cold email copywriting
   # or
   ollama pull gemma3:27b       # Deep technical reasoning
   ```
4. **Google Chrome**: Installed on the system (used for safe non-headless Playwright sessions to bypass Akamai WAF).
5. **Gmail Account & App Password**:
   - Generate a 16-character App Password at [Google App Passwords](https://myaccount.google.com/apppasswords).

---

## ⚡ Quickstart

### 1. Clone & Set Up Virtual Environment

```bash
git clone https://github.com/abhish12345/job_applier.git
cd job_applier

# Create virtual environment
python -m venv venv

# Activate virtual environment
# Windows (PowerShell):
.\venv\Scripts\Activate.ps1
# Linux / macOS:
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Install Playwright browser binaries
playwright install chromium
```

### 2. Configure Environment Variables

Copy the example file and update it with your credentials:

```bash
copy .env.example .env                      # Windows
copy screening_qa.example.json screening_qa.json
cp .env.example .env                        # Linux/macOS
cp screening_qa.example.json screening_qa.json
```

Key settings in `.env`:

```env
# ─── YOUR PROFILE & SCREENING DETAILS ─────────────────────
YOUR_NAME=Your Name
YOUR_ROLE=AI/ML Engineer
YOUR_SKILLS=Python, Machine Learning, Deep Learning, NLP, Generative AI, LLMs, RAG, PyTorch
YOUR_EXPERIENCE=2.5+ years
MAX_TARGET_EXPERIENCE=3

# ─── COMPENSATION & AVAILABILITY (Screening Questions) ────
CURRENT_CTC=5.00 LPA
EXPECTED_CTC=8.50 LPA
NOTICE_PERIOD=30 days
HIGHEST_QUALIFICATION=B.Tech in Computer Science / Electronics
CURRENT_LOCATION=Your City, India
OFFERS_IN_HAND=0
RELEVANT_EXPERIENCE=2 years

YOUR_MOBILE=+91-XXXXXXXXXX
YOUR_ALTERNATE_MOBILE=XXXXXXXXXX
YOUR_ALTERNATE_EMAIL=alternate@gmail.com
YOUR_LINKEDIN=https://www.linkedin.com/in/your-profile/
YOUR_GITHUB=https://github.com/your-username
YOUR_PORTFOLIO=https://your-portfolio.example.com/
RESUME_PATH=assets/resume.pdf

# ─── OLLAMA CONFIGURATION ─────────────────────────────────
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=qwen2.5:14b

# ─── SMTP CONFIGURATION ───────────────────────────────────
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_EMAIL=your_email@gmail.com
SMTP_PASSWORD=your_16_digit_app_password

# ─── WELLFOUND CONFIGURATION ──────────────────────────────
WELLFOUND_ROLE_SLUGS=machine-learning-engineer,ai-engineer,artificial-intelligence-engineer,deep-learning,computer-vision,natural-language-processing,data-scientist,data-engineer,analytics-engineer,python-developer,backend-engineer,software-engineer
WELLFOUND_LOCATION=india,bangalore,noida,gurgaon,hyderabad,remote
WF_SCRAPE_MODE=true             # true = live scrape, false = DB backlog apply
WF_HEADLESS=false               # false = visible browser, true = headless background
WF_EXPERIENCE_RANGE=0-3         # Target min-max years (or WF_MIN_EXPERIENCE / WF_MAX_EXPERIENCE)
WF_AUTO_APPLY=true              # Automatically submit Wellfound modal applications
WF_MAX_APPLIES_PER_DAY=120      # Rolling 24-hour application cap

# ─── NAUKRI CONFIGURATION ─────────────────────────────────
NAUKRI_KEYWORDS=machine learning engineer,artificial intelligence engineer,ai engineer,deep learning,ml engineer,deep learning engineer,python engineer
NAUKRI_LOCATIONS=               # Empty or "all" for Global/Worldwide search
NAUKRI_FRESHNESS_DAYS=7         # Filter jobs posted in last 7 days (0 = all time)
NAUKRI_MAX_TARGET_EXPERIENCE=3  # Maximum experience threshold in years
NAUKRI_SCRAPE_MODE=true         # true = scrape + apply, false = DB backlog apply
NAUKRI_AUTO_APPLY=true          # Native 1-click apply + screening chatbot solver
NAUKRI_HEADLESS=false           # Visible browser (Safe from Akamai WAF 403 block)
NAUKRI_MAX_APPLIES_PER_DAY=100  # Daily application cap

# ─── GLOBAL REMOTE RADAR (100% Automated Cold Email) ───────
RR_SOURCES=ashby,greenhouse,lever,hn_hiring
RR_SCRAPE_MODE=true             # true = fetch ATS/HN APIs + email, false = DB backlog
RR_FRESHNESS_DAYS=30            # Filter jobs posted within last 30 days
RR_MAX_TARGET_EXPERIENCE=3      # Maximum experience threshold in years
```

### 3. Add Your Resume

Place your resume PDF in the `assets/` directory:
```
assets/your_resume.pdf
```
Ensure `RESUME_PATH` in `.env` points to this file.

---

## 🔑 One-Time Authentication Setup

Platforms store session cookies locally so that future automated runs operate without re-prompting for credentials.

### LinkedIn Session Setup
Run the LinkedIn pipeline once:
```bash
python main.py
```
If no saved cookies are found, Playwright opens a browser window for you to log in. Cookies are saved to `session/cookies.json`.

### Wellfound Session Setup
Run the session saver tool:
```bash
python wellfound\tools\save_session.py
```
A browser window opens. Log in to Wellfound, navigate to the job feed, and press `ENTER` in your terminal. Cookies are saved to `wellfound/session/wf_cookies.json`.

### Naukri Session Setup
Run the dedicated session saver tool:
```bash
python naukri\tools\save_session.py
```
A visible browser window opens at the Naukri login page. Enter your credentials or mobile OTP. Once your dashboard loads, cookies are automatically saved to `naukri/session/naukri_cookies.json`.

### Naukrigulf Session Setup (UAE / Dubai)
Run the dedicated session saver tool:
```bash
python naukrigulf\tools\save_session.py
```
A visible Chrome window opens at Naukrigulf. Click **LOGIN**, sign in with your account, and cookies are automatically saved to `naukrigulf/session/naukrigulf_cookies.json`.

### Remote Radar Setup (No Account Required)
No accounts, logins, cookies, or API keys are needed for **Remote Radar**. It queries public **Ashby**, **Greenhouse**, and **Lever** startup ATS JSON APIs plus **Hacker News Who is Hiring**, and only uses your existing `.env` SMTP and Ollama configuration when sending personalized outreach emails.

---

## 🚀 Daily Usage

### Running the LinkedIn Pipeline

```bash
python main.py
```
- **Full Pipeline (`SCRAPE_MODE=true`)**: Scrapes LinkedIn for posts matching your keywords, extracts emails, filters relevance, verifies MX records, generates personalized AI emails, and sends them via SMTP.
- **Backlog Mode (`SCRAPE_MODE=false`)**: Skips browser scraping and directly generates/sends emails for un-contacted leads saved in MongoDB.

### Running the Wellfound Pipeline

```bash
python wellfound\main.py
```
- **Scrape & Auto-Apply (`WF_SCRAPE_MODE=true`)**: Scrapes verified role slugs via Wellfound's Apollo cache (skipping generic fallback redirects), filters by title relevance, `WF_EXPERIENCE_RANGE`, and hard eligibility clauses, submits native modals (with relocation priority, custom AI Q&A, and 24h quota guard), emails recruiters with `source="Wellfound"`, and prints an External ATS digest.
- **Backlog Apply (`WF_SCRAPE_MODE=false`)**: Skips the web scrape, loads remaining unapplied jobs from MongoDB, and applies up to the remaining 24-hour quota.

### Running the Naukri Pipeline

```bash
python naukri\main.py
```
- **Scrape & Auto-Apply (`NAUKRI_SCRAPE_MODE=true`)**: Scrapes matching jobs worldwide across target keywords with the 7-day freshness filter and experience threshold, uses multi-tier already-applied detection, auto-solves screening chatbots (with per-skill `2.5y`/`1.5y` experience rules), applies natively with your uploaded resume, halts cleanly on `"your daily quota is expired"` / form-fill limits, and extracts recruiter emails.
- **Backlog Apply (`NAUKRI_SCRAPE_MODE=false`)**: Applies directly to saved jobs stored in MongoDB.

### Running the Naukrigulf Pipeline (UAE / Dubai)

```bash
python naukrigulf\main.py
```
- Scrapes UAE & Dubai AI/ML/Python roles (`?sort=date`), filters out `> 3` yr, `SVP`/`Professor`/`30+ days ago`, and Emiratisation/UAE-national-only listings, submits **Easy Apply**, logs Q&A to `logs/screening_qa_log.json`, and emails any recruiter addresses found.

### Running Global Remote Radar

```bash
python remote_radar\main.py
```
- **Direct Startup ATS & HN Cold Email (`RR_SCRAPE_MODE=true`)**: Queries verified Ashby, Greenhouse, and Lever startup boards plus HN Hiring (no login or API key required), filters for Worldwide Remote, All-India relocation, or Visa-Sponsored roles (`<= 3` yrs, `<= 30` days), verifies MX records, and sends tailored Ollama cold emails via SMTP.
- **Backlog Mode (`RR_SCRAPE_MODE=false`)**: Skips API fetching and processes un-contacted Remote Radar leads already stored in MongoDB (`rr_scraped_jobs`).

### Shared Tools (Dashboard, ATS Export & Follow-Ups)

```bash
python tools\dashboard.py            # Unified MongoDB pipeline & quota dashboard across all 4 engines
python tools\export_external_ats.py  # Export external ATS apply links from Wellfound & Naukri to CSV
python tools\follow_up.py            # Automated 1st & 2nd follow-up emails (dry-run preview supported)
```

---

## ⚙️ Configuration Reference (`.env`)

| Variable | Description | Default |
|---|---|---|
| **LinkedIn** | | |
| `SCRAPE_MODE` | LinkedIn mode toggle (`true` = full scrape, `false` = DB backlog) | `true` |
| `LINKEDIN_SEARCH_QUERIES` | Comma-separated search phrases/hashtags | AI/ML queries |
| `MAX_POSTS_PER_SEARCH` | Max posts to inspect per query | `100` |
| **Wellfound** | | |
| `WELLFOUND_ROLE_SLUGS` | Comma-separated Wellfound `/role/r/<slug>` targets | 12 verified AI/ML/Data/SWE slugs |
| `WELLFOUND_LOCATION` | Comma-separated location slugs (`india,bangalore,noida,gurgaon,hyderabad,remote`) | `india` |
| `WF_SCRAPE_MODE` | Wellfound mode toggle (`true` = scrape, `false` = DB backlog apply) | `true` |
| `WF_HEADLESS` | Wellfound browser mode (`false` = visible, `true` = headless) | `true` (`HEADLESS`) |
| `WF_EXPERIENCE_RANGE` | Target experience range (`0-2`, `0-3`), or `WF_MIN_EXPERIENCE` / `WF_MAX_EXPERIENCE` | `0-3` |
| `WF_AUTO_APPLY` | Enable native Wellfound application submission | `true` |
| `WF_MAX_APPLIES_PER_DAY` | Rolling 24-hour safety cap for native Wellfound applications | `120` |
| `WF_APPLY_NOTE_MAX_WORDS` | Max word count for AI intro note | `80` |
| `WF_APPLY_COOLDOWN_DAYS` | Cooldown period before re-applying to the same Wellfound job | `30` |
| **Naukri.com** | | |
| `NAUKRI_SCRAPE_MODE` | Naukri mode toggle (`true` = scrape + apply, `false` = DB backlog apply) | `true` |
| `NAUKRI_AUTO_APPLY` | Enable native 1-click apply and screening chatbot solver | `true` |
| `NAUKRI_KEYWORDS` | Target search keywords | AI/ML/Python keywords |
| `NAUKRI_LOCATIONS` | Locations to search (blank or `all` = Global / Worldwide) | `""` (Global) |
| `NAUKRI_FRESHNESS_DAYS` | Filter for jobs posted in last N days (`0` = all time) | `7` |
| `NAUKRI_MAX_TARGET_EXPERIENCE`| Maximum allowed experience threshold in years | `3` |
| `NAUKRI_HEADLESS` | Browser mode (`false` = visible Chrome to bypass Akamai WAF) | `false` |
| `NAUKRI_MAX_APPLIES_PER_DAY` | Daily application limit | `100` |
| **Remote Radar** | | |
| `RR_SOURCES` | Comma-separated public JSON feeds (`himalayas,remotive,jobicy,remoteok,hn_hiring`) | All 5 feeds |
| `RR_SCRAPE_MODE` | Remote Radar mode (`true` = fetch public APIs + email, `false` = DB backlog) | `true` |
| `RR_CONTRACT_FIRST` | Prioritize contract, freelance, and consulting roles | `true` |
| `RR_MAX_TARGET_EXPERIENCE` | Maximum allowed experience threshold in years | `3` |
| **Screening & Compensation** | | |
| `CURRENT_CTC` | Current compensation package | `5.19 LPA` |
| `EXPECTED_CTC` | Desired compensation package | `8.50 LPA` |
| `NOTICE_PERIOD` | Joining availability | `30 days` |
| `HIGHEST_QUALIFICATION` | Educational qualification | `B.Tech in Electronics & Communication` |
| `CURRENT_LOCATION` | Present candidate state/country | `Uttar Pradesh, India` |
| `OFFERS_IN_HAND` | Competing offers count | `1` |
| `RELEVANT_EXPERIENCE` | Relevant domain experience | `2 years` |
| `YOUR_ALTERNATE_EMAIL` | Alternate contact email for screening forms | `alternate@example.com` |
| `YOUR_ALTERNATE_MOBILE` | Alternate phone number for screening forms | `9999999999` |
| `YOUR_PORTFOLIO` | Portfolio / personal site URL | `https://your-portfolio.example.com/` |
| **General Safety & Cooldown** | | |
| `EMAIL_COOLDOWN_DAYS` | Cooldown period before re-emailing the same address | `15` |
| `APPLY_COOLDOWN_DAYS` | Cooldown period before re-applying to the same job/company | `30` |
| `MAX_EMAILS_PER_DAY` | Safety cap for outbound cold emails per run | `40` |
| `DELAY_BETWEEN_EMAILS` | Humanized pause between emails in seconds (`30s` minimum jitter) | `60` |

---

## 🛡️ Anti-Detection & Reliability Features

1. **Akamai WAF Mitigation & Quota Detection (Naukri)**: Naukri's Akamai EdgeSuite Bot Manager blocks headless Chromium with HTTP 403 `Access Denied`. The automator launches Google Chrome (`channel="chrome"`) in non-headless mode with realistic viewport, locale, and anti-webdriver scripts, and detects `"your daily quota is expired"` / `"quota expired"` before checking 1-click success so the pipeline halts cleanly without false positives.
2. **Multi-Turn Chatbot Solver & Per-Skill Experience Rules (Naukri)**: Intelligently handles Naukri's conversational application drawer (`.chatbot_Drawer`), selecting radio options (`.ssrc__label`), filling text message areas (`.textArea`), clicking `.sendMsg`, and answering skill-specific experience prompts accurately (`2.5` years for core skills like Computer Vision/Image Processing/OpenCV/AI/ML/Python/Cloud Deployment, `1.5` years for secondary skills like C++).
3. **Scoped DOM & React Radio Handling (Wellfound)**: Excludes `<header>`/`<nav>` links from applied checks, targets specific `label[for="..."]` elements to trigger React `onChange` state on custom radios, and uses `MouseEvent`/`dispatchEvent` to bypass modal overlays.
4. **Mid-Run Session Recovery & Fast Navigation**: Uses `domcontentloaded` navigation to prevent third-party tracker timeouts, detects `/login` redirects mid-run to re-authenticate without falsely marking open jobs `closed`, and persists refreshed cookies.
5. **Apollo Cache Extraction**: Scrapes Wellfound's embedded `__NEXT_DATA__` JSON directly, skipping generic `/remote` redirects and updating existing MongoDB job documents on re-scrapes.
6. **Stealth Browser Context**: Automatically removes `navigator.webdriver`, configures realistic plugins, viewports, and locale headers.

---

## 🔒 Security & Privacy

- **All AI processing is local** via Ollama. No candidate data, post content, or recruiter details are shared with third-party LLM APIs.
- `.env`, session cookie files (`*cookies.json`), candidate PDFs (`assets/*.pdf`), and scraper debug logs are strictly excluded via `.gitignore`.
- Always review and adhere to the Terms of Service of respective platforms and relevant email communication laws (e.g., CAN-SPAM, GDPR).

---

## 📄 License

This project is licensed under the [MIT License](LICENSE).
