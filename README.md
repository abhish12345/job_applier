# 🚀 Autonomous AI Job Application & Cold Email Suite

An intelligent, multi-platform job application and recruitment outreach automation suite powered by **Local LLMs (Ollama)**, **Playwright**, and **MongoDB**. 

It automates the entire application lifecycle across **LinkedIn**, **Wellfound (AngelList)**, and **Naukri.com**:
1. **Scraping**: Collects posts and job listings with anti-bot evasion across all three platforms.
2. **Filtering**: Matches candidate keywords and enforces strict experience limits ($\le 3.0$ years) and posting freshness (e.g. last 15 days).
3. **Native Auto-Apply**: Completes application modals on Wellfound and handles conversational chatbot questionnaires on Naukri.com with real-time AI pitches and auto-filled CTC/notice period answers.
4. **AI Screening Question Solver with Fallback**: Answers open-ended screening questions dynamically using Ollama AI, with built-in domain template fallbacks when AI is offline.
5. **Email Extraction**: Discovers recruiter email addresses hidden inside job descriptions and postings.
6. **DNS & MX Verification**: Validates recipient mail servers in real time to prevent bounces.
7. **Local AI Email Generation**: Crafts spam-free (Score: 0), personalized outreach emails via Ollama (`gemma3:27b`, `gpt-oss:20b`).
8. **SMTP Dispatch**: Sends personalized emails with attached PDF resumes and human-like delays.
9. **Deduplication & Cooldown**: MongoDB tracks all past applications, external ATS links, and sent emails to prevent duplicate outreach.

---

## 📌 Architecture & Pipeline Flow

```
                                      ┌────────────────────────┐
                                      │   Target Search Query  │
                                      │ / Role Slugs / Keywords│
                                      └───────────┬────────────┘
                                                  │
                 ┌────────────────────────────────┼───────────────────────────────┐
                 │                                │                               │
                 ▼                                ▼                               ▼
      [ LinkedIn Pipeline ]            [ Wellfound Pipeline ]             [ Naukri Pipeline ]
     Scrapes recruiter posts          Extracts Apollo GraphQL            Scrapes search results
     via Playwright session           from Next.js (__NEXT_DATA__)       with freshness & exp filters
                 │                                │                               │
                 └────────────────────────────────┼───────────────────────────────┘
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
  - **Wellfound Automator**: Accesses live startup listings via Next.js Apollo cache state, clicks native "Apply" buttons, crafts contextual AI intro notes, and submits applications automatically.
  - **Naukri Automator**: Searches global/city job listings, handles 1-click apply, answers interactive screening chatbots (CTC, Notice Period, Qualification, Name, Contact, Walk-in), and logs external ATS career site links.
- **Ground Truth Knowledge Base (`screening_qa.json`)**:
  - Centralized candidate knowledge repository covering **34+ categorized scenarios** (Current/Expected CTC, Notice Period, Buyout, First/Last Name, Contact numbers, Relocation, WFO/Hybrid, Walk-in drives, Cooling periods, Service agreements, and Hands-on Tech stack).
  - Both text and numeric formats supported (e.g. returns `"8.50"` when forms ask for LPA in numbers, or `"30"` when asked in days).
- **AI Knowledge-Base Reasoning with 0ms Word-Based Fallback**:
  - **Primary**: Local/Remote LLM (`qwen2.5:14b`, `gemma3:27b`) reasons over the candidate knowledge base context to deliver tailored, grounded answers without hallucinations.
  - **Fallback**: If Ollama is offline, unreachable, or times out, the engine seamlessly routes to instant (0ms) deterministic word-based matching.
- **Interleaved Streaming AI Email Generation & SMTP Dispatch**:
  - Eliminates slow sequential batch processing by interleaving Ollama generation with immediate SMTP delivery and MongoDB logging.
  - **Dynamic Pacing**: Generation time is absorbed into the anti-spam delay (`delay = max(5s, base_delay - gen_time)`), cutting overall run time by up to 40% while preserving Gmail reputation.
- **Cooling Period & Walk-in Protection**:
  - Automatically selects `"No"` for prior interview history within 6 months to bypass cooling period rejections.
  - Automatically selects `"Yes"` for in-person walk-in drives, background verification, and work authorization.
- **Local AI (Zero API Cost & Privacy)**: Runs entirely locally or over a private network with Ollama models (`qwen2.5:14b`, `command-r:35b`, `gemma3:27b`).
- **Anti-Spam Verification**: Enforces professional tone guidelines and strips trigger buzzwords, formatting emails as RFC-compliant `multipart/mixed` and `multipart/alternative`.
- **Deliverability Protection**: Checks MX records before sending to protect sender domain reputation and prevent bounces.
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
│   ├── main.py                 # Naukri automation orchestrator
│   ├── config.py               # Naukri-specific settings, limits, & candidate profile
│   ├── database/
│   │   └── mongo_handler.py    # Dedicated MongoDB collections (naukri_*)
│   ├── scraper/
│   │   ├── job_scraper.py      # Search page scraper (titles, exp, salary, freshness)
│   │   └── auto_apply.py       # 1-click apply + multi-turn chatbot solver (AI + fallback)
│   ├── session/
│   │   ├── session_manager.py  # Session restoration & stealth Chrome launcher
│   │   └── naukri_cookies.json # Saved session cookies (gitignored)
│   └── tools/
│       └── save_session.py     # One-time interactive manual login tool
│
├── wellfound/                  # Wellfound (AngelList) subsystem
│   ├── main.py                 # Wellfound automation entry point
│   ├── config.py               # Wellfound-specific settings & limits
│   ├── database/
│   │   └── mongo_handler.py    # Wellfound collections handler (wf_*)
│   ├── scraper/
│   │   ├── job_scraper.py      # Apollo GraphQL cache extraction (__NEXT_DATA__)
│   │   └── auto_apply.py       # Modal auto-apply + AI intro note & screening solver
│   ├── session/
│   │   ├── session_manager.py  # Session restoration & stealth context
│   │   └── wf_cookies.json     # Saved session cookies (gitignored)
│   └── tools/
│       └── save_session.py     # One-time interactive manual login tool
│
├── scraper/                    # LinkedIn scraping subsystem
│   ├── linkedin_scraper.py     # Feed parser & continuous scroll engine
│   ├── email_extractor.py      # Regex & heuristic email parser
│   └── session_manager.py      # LinkedIn cookies & browser context
│
├── ai/                         # Shared LLM integration
│   ├── ollama_handler.py       # Ollama API client & spam scoring engine
│   └── relevance_filter.py     # Regex & keyword candidate matching
│
├── mailer/                     # Email sending subsystem
│   ├── smtp_handler.py         # Multi-part MIME SMTP mailer with PDF attachment
│   └── email_verifier.py       # Syntax, disposable email, and DNS MX verifier
│
├── database/                   # Shared MongoDB operations
│   └── mongo_handler.py        # LinkedIn database handler (deduplication & cooldown)
│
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
copy .env.example .env     # On Windows
cp .env.example .env       # On Linux/macOS
```

Key settings in `.env`:

```env
# ─── YOUR PROFILE & SCREENING DETAILS ─────────────────────
YOUR_NAME=Abhishek Kumar
YOUR_ROLE=AI/ML Engineer
YOUR_SKILLS=Python, Machine Learning, Deep Learning, NLP, Generative AI, LLMs, RAG, PyTorch
YOUR_EXPERIENCE=2.5+ years
MAX_TARGET_EXPERIENCE=3

# ─── COMPENSATION & AVAILABILITY (Screening Questions) ────
CURRENT_CTC=5.19 LPA
EXPECTED_CTC=8.50 LPA
NOTICE_PERIOD=30 days
HIGHEST_QUALIFICATION=B.Tech in Electronics & Communication
CURRENT_LOCATION=Noida, UP
OFFERS_IN_HAND=1
RELEVANT_EXPERIENCE=2 years

YOUR_MOBILE=+91-XXXXXXXXXX
YOUR_LINKEDIN=https://www.linkedin.com/in/your-profile/
YOUR_GITHUB=https://github.com/your-username
RESUME_PATH=assets/resume.pdf

# ─── OLLAMA CONFIGURATION ─────────────────────────────────
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=gemma3:27b

# ─── SMTP CONFIGURATION ───────────────────────────────────
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_EMAIL=your_email@gmail.com
SMTP_PASSWORD=your_16_digit_app_password

# ─── WELLFOUND CONFIGURATION ──────────────────────────────
WF_SCRAPE_MODE=false            # true = live scrape, false = DB backlog apply
WF_AUTO_APPLY=true              # Automatically submit Wellfound modal applications
WF_MAX_APPLIES_PER_DAY=40

# ─── NAUKRI CONFIGURATION ─────────────────────────────────
NAUKRI_KEYWORDS=machine learning engineer,artificial intelligence engineer,ai engineer,deep learning,ml engineer,deep learning engineer,python engineer
NAUKRI_LOCATIONS=               # Empty or "all" for Global/Worldwide search
NAUKRI_FRESHNESS_DAYS=15        # Filter jobs posted in last 15 days (0 = all time)
NAUKRI_MAX_TARGET_EXPERIENCE=3  # Maximum experience threshold in years
NAUKRI_SCRAPE_MODE=true         # true = scrape + apply, false = DB backlog apply
NAUKRI_AUTO_APPLY=true          # Native 1-click apply + screening chatbot solver
NAUKRI_HEADLESS=false           # Visible browser (Safe from Akamai WAF 403 block)
NAUKRI_MAX_APPLIES_PER_DAY=40   # Daily application cap
```

### 3. Add Your Resume

Place your resume PDF in the `assets/` directory:
```
assets/Abhishek_Kumar.pdf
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
- **Scrape & Auto-Apply (`WF_SCRAPE_MODE=true`)**: Scrapes target role listings via Wellfound's Apollo cache, saves them to MongoDB, applies natively, and emails recruiters.
- **Backlog Apply (`WF_SCRAPE_MODE=false`)**: Skips the web scrape, loads remaining unapplied jobs from MongoDB, and applies to the next daily batch (e.g., 40 applications/day) with custom AI intro pitches.

### Running the Naukri Pipeline

```bash
python naukri\main.py
```
- **Scrape & Auto-Apply (`NAUKRI_SCRAPE_MODE=true`)**: Scrapes matching jobs worldwide across target keywords with the 15-day freshness filter and $\le 3.0$ years experience, auto-solves screening questionnaires/chatbots, applies natively with your uploaded resume, and extracts recruiter emails.
- **Backlog Apply (`NAUKRI_SCRAPE_MODE=false`)**: Applies directly to saved jobs stored in MongoDB.

---

## ⚙️ Configuration Reference (`.env`)

| Variable | Description | Default |
|---|---|---|
| **LinkedIn** | | |
| `SCRAPE_MODE` | LinkedIn mode toggle (`true` = full scrape, `false` = DB backlog) | `true` |
| `LINKEDIN_SEARCH_QUERIES` | Comma-separated search phrases/hashtags | AI/ML queries |
| `MAX_POSTS_PER_SEARCH` | Max posts to inspect per query | `100` |
| **Wellfound** | | |
| `WF_SCRAPE_MODE` | Wellfound mode toggle (`true` = scrape, `false` = DB backlog apply) | `false` |
| `WF_AUTO_APPLY` | Enable native Wellfound application submission | `true` |
| `WF_MAX_APPLIES_PER_DAY` | Safety cap for native Wellfound applications per run | `40` |
| `WF_APPLY_NOTE_MAX_WORDS` | Max word count for AI intro note | `80` |
| **Naukri.com** | | |
| `NAUKRI_SCRAPE_MODE` | Naukri mode toggle (`true` = scrape + apply, `false` = DB backlog apply) | `true` |
| `NAUKRI_AUTO_APPLY` | Enable native 1-click apply and screening chatbot solver | `true` |
| `NAUKRI_KEYWORDS` | Target search keywords | AI/ML/Python keywords |
| `NAUKRI_LOCATIONS` | Locations to search (blank or `all` = Global / Worldwide) | `""` (Global) |
| `NAUKRI_FRESHNESS_DAYS` | Filter for jobs posted in last N days (`0` = all time) | `15` |
| `NAUKRI_MAX_TARGET_EXPERIENCE`| Maximum allowed experience threshold in years | `3` |
| `NAUKRI_HEADLESS` | Browser mode (`false` = visible Chrome to bypass Akamai WAF) | `false` |
| `NAUKRI_MAX_APPLIES_PER_DAY` | Daily application limit | `40` |
| **Screening & Compensation** | | |
| `CURRENT_CTC` | Current compensation package | `5.19 LPA` |
| `EXPECTED_CTC` | Desired compensation package | `8.50 LPA` |
| `NOTICE_PERIOD` | Joining availability | `30 days` |
| `HIGHEST_QUALIFICATION` | Educational qualification | `B.Tech in Electronics & Communication` |
| `CURRENT_LOCATION` | Present candidate city | `Noida, UP` |
| `OFFERS_IN_HAND` | Competing offers count | `1` |
| `RELEVANT_EXPERIENCE` | Relevant domain experience | `2 years` |
| **General Safety & Cooldown** | | |
| `EMAIL_COOLDOWN_DAYS` | Cooldown period before re-emailing the same address | `15` |
| `APPLY_COOLDOWN_DAYS` | Cooldown period before re-applying to the same job/company | `30` |
| `MAX_EMAILS_PER_DAY` | Safety cap for outbound cold emails per run | `30` |
| `DELAY_BETWEEN_EMAILS` | Humanized pause between emails in seconds | `20` |

---

## 🛡️ Anti-Detection & Reliability Features

1. **Akamai WAF Mitigation (Naukri)**: Naukri's Akamai EdgeSuite Bot Manager blocks headless Chromium with HTTP 403 `Access Denied`. The automator launches Google Chrome (`channel="chrome"`) in non-headless mode with realistic viewport, locale, and anti-webdriver scripts, ensuring high reliability.
2. **Multi-Turn Chatbot Solver**: Intelligently handles Naukri's conversational application drawer (`.chatbot_Drawer`), selecting radio options (`.ssrc__label`), filling text message areas (`.textArea`), and clicking `.sendMsg`.
3. **React Modal Overlay Bypass (Wellfound)**: Wellfound's React modal overlays intercept standard pointer clicks. The automator dispatches native JavaScript events (`MouseEvent`, `dispatchEvent`) directly to bypass overlays.
4. **React Controlled Input State**: Text inputs and pitches are injected via native prototype setters (`HTMLTextAreaElement.prototype.value`) alongside `input` and `change` events so React state synchronizes accurately.
5. **Apollo Cache Extraction**: Scrapes Wellfound's embedded `__NEXT_DATA__` JSON directly, bypassing DOM parsing instability and dynamic CSS obfuscation.
6. **Stealth Browser Context**: Automatically removes `navigator.webdriver`, configures realistic plugins, viewports, and locale headers.

---

## 🔒 Security & Privacy

- **All AI processing is local** via Ollama. No candidate data, post content, or recruiter details are shared with third-party LLM APIs.
- `.env`, session cookie files (`*cookies.json`), candidate PDFs (`assets/*.pdf`), and scraper debug logs are strictly excluded via `.gitignore`.
- Always review and adhere to the Terms of Service of respective platforms and relevant email communication laws (e.g., CAN-SPAM, GDPR).

---

## 📄 License

This project is licensed under the [MIT License](LICENSE).
