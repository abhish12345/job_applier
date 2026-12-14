"""
naukri/scraper/auto_apply.py
Automates the Naukri native "Apply" flow:
1. 1-Click Native Apply with uploaded resume.
2. Intelligent screening questionnaire & chatbot solver:
   - Current CTC (5.19 LPA)
   - Expected CTC (9.00 LPA)
   - Notice Period (Immediately)
   - Highest Qualification (B.Tech in Electronics & Communication)
   - Current Location (Noida, UP)
   - Offers in Hand (1)
   - Total Exp (2.5 years) & Relevant Exp (2 years)
"""

import sys
import time
import random
import re
import json
from pathlib import Path
import requests
from playwright.sync_api import Page
from utils.qa_logger import log_qa_entry, update_job_qa_status

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

EMAIL_REGEX = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
IGNORE_DOMAINS = {
    "naukri.com", "infoedge.com", "example.com", "company.com", "domain.com", "w3.org"
}

_SCREENING_DATA_CACHE = None


def _load_screening_knowledge_base() -> tuple[list[dict], str, dict]:
    """
    Load screening_qa.json and return:
    1. keyword_qa_rules (list of rule dicts for word-based matching)
    2. kb_text (formatted knowledge base string for Gemma 3 reasoning context)
    3. candidate_profile (candidate dict)
    """
    global _SCREENING_DATA_CACHE
    if _SCREENING_DATA_CACHE is not None:
        return _SCREENING_DATA_CACHE

    rules = []
    profile = {}
    kb_text = ""

    possible_paths = [
        Path(__file__).resolve().parents[2] / "screening_qa.json",
        Path.cwd() / "screening_qa.json",
    ]
    data = None
    for p in possible_paths:
        if p.is_file():
            try:
                with open(p, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    break
            except Exception:
                pass

    if data:
        profile = data.get("candidate_profile", {})
        rules = data.get("keyword_qa_rules", [])

        # Build clean knowledge base context for Gemma 3 reasoning
        kb_lines = [
            f"Candidate: {profile.get('name', 'Abhishek Kumar')} (First: {profile.get('first_name', 'Abhishek')}, Last: {profile.get('last_name', 'Kumar')})",
            f"Primary Email: {profile.get('email', 'candidate@example.com')} | Primary Mobile: {profile.get('mobile', '+91-0000000000')}",
            f"Alternate Email: {profile.get('alternate_email', 'alternate@example.com')} | Alternate Mobile / Phone: {profile.get('alternate_mobile', '9999999999')}",
            f"LinkedIn Profile URL: {profile.get('linkedin', 'https://www.linkedin.com/in/your-profile/')}",
            f"GitHub Profile URL: {profile.get('github', 'https://github.com/abhish12345')}",
            f"Portfolio Website URL: {profile.get('portfolio', 'https://your-portfolio.example.com/')}",
            f"Role: {profile.get('role', 'AI/ML Engineer')}",
            f"Total Experience: {profile.get('total_experience', '2.5+ years')} (Relevant in AI/ML: {profile.get('relevant_experience', '2 years')})",
            f"Current CTC: {profile.get('current_ctc', '5.19 LPA')} | Expected CTC: {profile.get('expected_ctc', '8.50 LPA')} (Negotiable: Yes)",
            f"Notice Period: {profile.get('notice_period', '30 days')} (Currently serving notice: Yes, Notice buyout: Open)",
            f"Current Location: {profile.get('current_location', 'Noida, UP')} (Relocation: Willing to relocate, Work Mode: Open to WFO/Hybrid)",
            f"Company History: Never previously applied or interviewed with the company",
            f"Walk-in / In-Person Interview: Ready and available to attend walk-in drive in person",
            f"Service Bond: No, not open to service agreement bonds",
            f"Shift Flexibility: Yes, comfortable in flexible shifts | Weekend Support: Yes, available for on-call",
            f"Education: {profile.get('highest_qualification', 'B.Tech in Electronics & Communication')} (Graduated: {profile.get('graduation_year', '2022')}, Backlogs: None)",
            f"Offers in Hand: {profile.get('offers_in_hand', '1')}",
            f"Technical Skills: {profile.get('key_skills', 'Python, Machine Learning, Deep Learning, Computer Vision, OpenCV, Image Processing, YOLO, Generative AI, LLMs, RAG, PyTorch, LangChain, FastAPI, Docker, Cloud Deployment (AWS, Azure), Databricks, SQL, MongoDB')}",
            "Skill Experience Breakdown: 2.5 years in Computer Vision, Image Processing, OpenCV, YOLO, AI, Machine Learning, Deep Learning, LLMs, RAG, GenAI, Python, FastAPI, and Cloud Deployment (AWS, Azure, Docker, MLOps). 1.5 years in any other secondary technical skill (such as C++, Java, etc.). Never answer No to 'how many years / how much experience' skill questions.",
            f"Provident Fund (PF): Yes, having PF in current company with active UAN",
            f"Ex-Employee Status: No, not an ex-employee or former employee of the hiring company",
            f"Background Verification: Clean legal record, authorized to work in India",
            f"Documents: All relieving letters, payslips, and education documents ready",
        ]
        kb_text = "\n".join(kb_lines)

    _SCREENING_DATA_CACHE = (rules, kb_text, profile)
    return _SCREENING_DATA_CACHE


CORE_2_5_SKILL_PHRASES = [
    "computer vision", "opencv", "image processing", "yolo", "object detection", "segmentation",
    "machine learning", "deep learning", "artificial intelligence", "generative ai", "genai",
    "llm", "rag", "retrieval augmented generation", "langchain", "llamaindex", "transformers",
    "huggingface", "pytorch", "tensorflow", "scikit-learn", "data science", "data scientist",
    "neural network", "image and video", "video data", "temporal model",
    "agentic", "model context protocol", "python", "fastapi", "fast api", "flask", "django",
    "cloud", "deployment", "aws", "azure", "gcp", "docker", "kubernetes", "mlops", "ci/cd",
    "databricks", "pyspark", "sql", "mongodb",
]
CORE_2_5_SHORT_TOKENS = ["ai", "ml", "cv", "dl", "nlp", "ocr", "mcp"]


def _resolve_skill_experience(q_lower: str) -> str | None:
    """
    When asked for years/duration of experience in a skill:
    - Core skills (Computer Vision, Image Processing, AI/ML, Python, Cloud/Deployment) -> '2.5'
    - Any other skill (e.g. C++, Java, Go, etc.) -> '1.5'
    Returns None if the question is not asking for experience years/duration.
    """
    if any(w in q_lower for w in ["rate yourself", "rating", "out of 10", "ctc", "salary", "notice", "offer", "days", "join", "lwd", "working day"]):
        return None
    asks_years = any(w in q_lower for w in [
        "how many", "how much", "years", "yrs", "in year", "number of year", "duration",
    ])
    is_yes_no_prompt = bool(re.match(r"^(?:do|have|are|did|can|is|were|will|would)\s+you\b|^(?:which|what)\b", q_lower.strip()))
    is_open_ended = any(p in q_lower for p in ("explain ", "describe ", "tell us", "project you", "briefly")) or bool(
        re.search(r"\b(?:which|what)\s+(?:areas|technologies|skills|tools|models|frameworks|languages)\b", q_lower)
    )
    if (is_yes_no_prompt or is_open_ended) and not asks_years:
        return None
    asks_duration = asks_years or any(w in q_lower for w in [
        "experience in", "experience with", "exp in", "exp with",
    ])
    if not asks_duration:
        return None
    if any(t in q_lower for t in ["total experience", "total exp", "overall experience", "relevant exp", "relevant experience"]):
        return None

    is_core = any(p in q_lower for p in CORE_2_5_SKILL_PHRASES) or any(
        re.search(r"\b" + re.escape(tok) + r"\b", q_lower) for tok in CORE_2_5_SHORT_TOKENS
    )
    return "2.5" if is_core else "1.5"


def _word_based_screening_answer(clean_q: str, candidate: dict, job: dict) -> str:
    """
    Deterministic word-based screening answer engine (used directly and as safe fallback).
    Evaluates screening_qa.json rules first, then core candidate rules and tech rules.
    """
    q_lower = clean_q.lower()

    # 0. Per-skill experience duration questions (e.g. "How many experience in OpenCV / C++?")
    skill_yrs = _resolve_skill_experience(q_lower)
    if skill_yrs is not None:
        return skill_yrs

    # 0b. Deterministic Compensation & CTC (before generic keyword rules like 'variable')
    if any(k in q_lower for k in ["expected ctc", "desired ctc", "expected salary", "desired salary", "expected package", "expected compensation", "desired compensation", "ectc"]):
        if any(w in q_lower for w in ["lakh", "number", "in lpa", "fixed"]):
            return "8.50"
        return candidate.get("expected_ctc", "8.50 LPA")
    if any(k in q_lower for k in ["current ctc", "present ctc", "current salary", "present salary", "current package", "current compensation", "present compensation", "fixed ctc", "fixed & variable", "ctc"]):
        if any(w in q_lower for w in ["lakh", "number", "in lpa", "fixed", "variable"]):
            return "5.19"
        return candidate.get("current_ctc", "5.19 LPA")
    if any(k in q_lower for k in ["last working day", "lwd", "how many days", "days can you join"]):
        return "30" if "how many days" in q_lower else candidate.get("notice_period", "30 days")
    if any(k in q_lower for k in ["current location", "current locality", "hometown"]):
        return "Noida"
    if any(k in q_lower for k in ["preferred location", "preferred job location"]):
        return "Noida, Bengaluru, Hyderabad"
    if "middle name" in q_lower:
        return "NA"

    rules, _, _ = _load_screening_knowledge_base()
    needs_number = any(w in q_lower for w in ["number", "digit", "in lpa", "in lakh", "lakh", "in year", "in days", "how many", "how much", "years", "yrs"])

    # 1. Check keyword rules from screening_qa.json
    for rule in rules:
        keywords = rule.get("keywords", [])
        if any(k in q_lower for k in keywords):
            if needs_number and rule.get("numeric_answer"):
                return str(rule["numeric_answer"])
            return str(rule.get("answer", ""))

    # 2. Name & Contact Info (Alternate fields checked before generic)
    if any(k in q_lower for k in [
        "alternate email", "alternative email", "secondary email", "alternate mail", "alternative mail",
        "second email", "secondary mail", "other email", "other mail", "backup email"
    ]):
        return candidate.get("alternate_email", "alternate@example.com")

    if any(k in q_lower for k in [
        "alternate mobile", "alternate phone", "alternate contact", "alternative mobile", "alternative phone",
        "secondary mobile", "secondary phone", "secondary contact", "second mobile", "second phone", "second contact",
        "other mobile", "other phone", "other contact", "emergency contact", "emergency mobile", "emergency phone"
    ]):
        alt_mob = candidate.get("alternate_mobile", candidate.get("alternate_phone", "9999999999"))
        return re.sub(r"\D", "", alt_mob)[-10:]

    if any(k in q_lower for k in ["linkedin"]):
        return candidate.get("linkedin", "https://www.linkedin.com/in/your-profile/")
    if any(k in q_lower for k in ["github", "git repo"]):
        return candidate.get("github", "https://github.com/abhish12345")
    if any(k in q_lower for k in ["portfolio", "website", "personal link", "personal site"]):
        return candidate.get("portfolio", "https://your-portfolio.example.com/")

    if any(k in q_lower for k in ["first name", "given name"]):
        return candidate.get("first_name", candidate.get("name", "Abhishek Kumar").split()[0])
    if any(k in q_lower for k in ["last name", "family name", "surname"]):
        parts = candidate.get("name", "Abhishek Kumar").split()
        return candidate.get("last_name", parts[-1] if len(parts) > 1 else "Kumar")
    if any(k in q_lower for k in ["full name", "your name", "candidate name", "what is your name"]):
        return candidate.get("name", "Abhishek Kumar")
    if any(k in q_lower for k in ["email", "e-mail", "mail address"]):
        return candidate.get("email", "candidate@example.com")
    if any(k in q_lower for k in ["phone", "mobile", "contact number", "whatsapp number"]):
        mob = candidate.get("mobile", candidate.get("phone", "+91-0000000000"))
        if any(w in q_lower for w in ["digit", "10", "number"]):
            return re.sub(r"\D", "", mob)[-10:]
        return mob

    # 3. Ex-Employee & Previous Employment with Organization
    if any(k in q_lower for k in [
        "ex-employee", "ex employee", "former employee", "previously employed", "worked here before",
        "past employee", "ex-any", "worked with this company", "worked in this company",
        "worked with the organization", "worked with infosys", "worked with tcs", "alumni", "are you an ex"
    ]):
        return "No, I am not an ex-employee of the company."

    # 4. Provident Fund (PF) / EPF / UAN
    if any(k in q_lower for k in [
        "having pf", "have pf", "pf in current company", "provident fund", "epf", "uan",
        "pf deduction", "pf account", "enrolled in pf", "pf facility", "having a pf"
    ]):
        return "Yes, having PF in current company."

    # 5. Previous Interview / Application (cooling period)
    if any(k in q_lower for k in [
        "previously applied", "applied previously", "interviewed by", "interviewed before",
        "attended interview", "appeared for interview", "applied before", "interviewed previously",
        "applied in", "interviewed in"
    ]):
        return "No, I have not previously applied or interviewed with the company."

    # 4. Walk-in Drive / In-Person Interview Availability
    if any(k in q_lower for k in [
        "walk-in", "walkin", "walk in", "drive", "in-person", "in person",
        "f2f", "face to face", "ready to attend", "attend interview in person"
    ]):
        return "Yes, ready and available to attend the walk-in drive in person."

    # 5. Notice Period & Availability
    if any(k in q_lower for k in ["serving notice", "currently serving", "on notice"]):
        return "Currently serving notice period, available to join in 30 days."
    if any(k in q_lower for k in ["notice", "availability", "how soon", "joining period", "start date"]):
        if any(w in q_lower for w in ["days", "in days", "number"]):
            return "30"
        return candidate.get("notice_period", "30 days")

    # 6. Experience Questions (overall vs relevant)
    if any(k in q_lower for k in ["relevant exp", "relevant experience"]):
        if any(w in q_lower for w in ["number", "digit", "in year"]):
            return "2"
        return str(candidate.get("relevant_exp", "2 years"))
    if any(k in q_lower for k in [
        "year of experience", "years of experience", "total experience", "total exp",
        "how much year", "how many year", "how much exp", "how many exp", "how much experience",
        "overall experience", "work experience", "experience do you have"
    ]):
        if any(w in q_lower for w in ["number", "digit", "in year"]):
            return "2.5"
        return str(candidate.get("experience", candidate.get("exp", "2.5 years")))

    # 7. Compensation & CTC
    if any(k in q_lower for k in ["expected ctc", "desired ctc", "expected salary", "desired salary", "expected package", "ectc"]):
        if any(w in q_lower for w in ["lakh", "number", "in lpa", "fixed"]):
            return "8.50"
        return candidate.get("expected_ctc", "8.50 LPA")
    if any(k in q_lower for k in ["current ctc", "present ctc", "current salary", "present salary", "current package", "fixed ctc", "fixed & variable", "ctc"]):
        if any(w in q_lower for w in ["lakh", "number", "in lpa", "fixed", "variable"]):
            return "5.19"
        return candidate.get("current_ctc", "5.19 LPA")

    # 8. Relocation & Work Mode
    if any(k in q_lower for k in ["relocate", "relocation", "willing to move", "open to relocate"]):
        return "Yes, willing to relocate."
    if any(k in q_lower for k in ["work from office", "wfo", "hybrid", "onsite", "on-site", "office"]):
        return "Yes, comfortable working from office / hybrid mode."
    if any(k in q_lower for k in ["shift", "rotational", "night shift", "uk shift", "us shift"]):
        return "Yes, comfortable working in flexible shifts."

    # 9. Background Verification & Work Authorization
    if any(k in q_lower for k in [
        "background check", "background verification", "bgv", "work authorization",
        "authorized to work", "legal right", "citizen"
    ]):
        return "Yes, authorized to work and open to background verification."

    # 10. Offers in hand
    if any(k in q_lower for k in ["offer in hand", "competing offer", "any offer", "offers in hand"]):
        return str(candidate.get("offers_in_hand", "1"))

    # 11. Qualification & Education
    if any(k in q_lower for k in ["qualification", "degree", "education", "highest study", "college", "university"]):
        return candidate.get("highest_qualification", "B.Tech in Electronics & Communication")

    # 12. Current Location
    if any(k in q_lower for k in ["current location", "where are you located", "based in", "city", "residence", "staying"]):
        return candidate.get("current_location", "Noida, UP")

    # 13. Specific Hands-On Tech Experience
    if "databricks" in q_lower or "pyspark" in q_lower:
        return "Yes, extensive hands-on experience building and deploying data and ML pipelines in Databricks."
    if any(k in q_lower for k in ["chatbot", "genai", "llm", "ai agent", "generative ai", "rag"]):
        return "Yes, built and deployed end-to-end GenAI solutions, LLM agents, and RAG pipelines using LangChain and FastAPI."
    if any(k in q_lower for k in ["mlops", "docker", "kubernetes", "ci/cd", "deployment"]):
        return "Yes, experienced in containerizing and deploying scalable ML models with Docker, FastAPI, and CI/CD."
    if any(k in q_lower for k in ["computer vision", "opencv", "yolo", "image"]):
        return "Yes, experienced in building and deploying Computer Vision models using PyTorch, OpenCV, and YOLO."
    if any(k in q_lower for k in ["pytorch", "tensorflow", "deep learning", "nlp"]):
        return "Yes, extensive hands-on experience with Python, PyTorch, and deep learning architectures."

    # 14. General Affirmative for "Are you / Have you / Do you / Can you"
    if q_lower.startswith(("are you", "have you", "do you", "can you", "will you", "is there")):
        return "Yes, confirmed."

    # 15. Fallbacks for open-ended questions
    if any(k in q_lower for k in ["certif", "course", "training"]):
        return "Certified in Machine Learning, Deep Learning, and Generative AI pipelines."
    if any(k in q_lower for k in ["why", "fit", "reason", "interest"]):
        return f"Passionate about deploying scalable ML/AI models with hands-on expertise in {candidate.get('role', 'AI/ML')}."
    if any(k in q_lower for k in ["project", "achievement", "describe", "explain"]):
        return "Built end-to-end ML, RAG, and LLM applications using Python, PyTorch, Docker, and FastAPI."
    if any(k in q_lower for k in ["tool", "skill", "tech", "stack"]):
        return candidate.get("skills", "Python, Machine Learning, Deep Learning, PyTorch, LLMs, FastAPI, MongoDB")

    return f"Experienced {candidate.get('role', 'AI/ML Engineer')} with hands-on delivery in Python, Machine Learning, and GenAI."


def extract_emails_from_text(text: str) -> list[str]:
    raw = EMAIL_REGEX.findall(text)
    clean = []
    for e in raw:
        d = e.split("@")[-1].lower()
        if d not in IGNORE_DOMAINS and len(e) < 60:
            clean.append(e.lower())
    return list(set(clean))


def generate_ai_screening_answer(
    question: str,
    candidate: dict,
    job: dict,
    ollama_base: str = "",
    ollama_model: str = "",
) -> str:
    """
    Generate dynamic screening answers using Gemma 3 Reasoning with Knowledge Base grounding,
    backed by automatic deterministic word-based fallback if the model is unreachable.
    """
    clean_q = question.strip()
    if not clean_q:
        return "Yes"

    # Deterministic per-skill experience duration (2.5 for CV/Image/AI/ML/Python/Cloud, 1.5 for others like C++)
    skill_yrs = _resolve_skill_experience(clean_q.lower())
    if skill_yrs is not None:
        return skill_yrs

    # Deterministic CTC / ECTC guard (avoid LLM confusing Current vs Expected CTC)
    if any(k in clean_q.lower() for k in ("ctc", "ectc", "salary", "compensation", "package", "last working day", "lwd", "middle name", "how many days", "days can you join", "current location", "current locality", "preferred location", "preferred job location", "hometown")):
        return _word_based_screening_answer(clean_q, candidate, job)

    # Step 1: If Ollama model is available, use Gemma 3 with Knowledge Base grounding
    if ollama_base and ollama_model:
        try:
            _, kb_text, _ = _load_screening_knowledge_base()
            prompt = (
                "You are an expert screening assistant answering for candidate Abhishek Kumar.\n"
                "Use ONLY the Candidate Knowledge Base below to reason and answer the screening question.\n\n"
                "[CANDIDATE KNOWLEDGE BASE]\n"
                f"{kb_text}\n\n"
                f"Job Context: '{job.get('title', 'AI Engineer')}' at '{job.get('company', 'Company')}'\n"
                f"Screening Question: \"{clean_q}\"\n\n"
                "Instructions:\n"
                "1. Answer strictly based on the Knowledge Base facts above. Do not invent or assume anything outside it.\n"
                "2. If the question asks for a number, days, or amount, output ONLY that value (e.g. '8.50', '30', '2.5').\n"
                "3. If it is a Yes/No question, begin directly with Yes or No.\n"
                "4. Keep the answer direct, authentic, professional, and under 25 words.\n"
                "5. Return ONLY the exact answer string. No quotes, greetings, or preamble."
            )
            resp = requests.post(
                f"{ollama_base}/api/generate",
                json={
                    "model": ollama_model,
                    "prompt": prompt,
                    "stream": False,
                    "options": {
                        "num_predict": 45,
                        "temperature": 0.2,
                        "top_p": 0.9,
                    }
                },
                timeout=12,
            )
            if resp.status_code == 200:
                answer = resp.json().get("response", "").strip().strip('"').strip("'")
                negative_phrases = [
                    "knowledge base", "not provided", "not mentioned", "not available",
                    "not specified", "no linkedin", "no alternate", "no github", "unknown"
                ]
                is_bare_no_on_tech = answer.lower().strip(". ") == "no" and not any(
                    ex in clean_q.lower() for ex in ("ex-employee", "former employee", "previously", "bond", "work permit", "sponsorship", "backlog")
                )
                if answer and not is_bare_no_on_tech and not any(neg in answer.lower() for neg in negative_phrases):
                    return answer
        except Exception:
            # Model offline, timeout, or network error -> seamlessly fall back to word-based engine
            pass

    # Step 2: Fallback to deterministic word-based handling
    return _word_based_screening_answer(clean_q, candidate, job)


def _js_click_el(page: Page, element) -> None:
    """Click a Playwright element handle via JavaScript."""
    try:
        element.evaluate("""el => {
            try { el.click(); } catch (e) {}
            el.dispatchEvent(new MouseEvent('click', {bubbles: true, cancelable: true, view: window}));
        }""")
    except Exception:
        pass


def _close_any_modal(page: Page) -> None:
    """Dismiss any overlay or popup via Escape key."""
    try:
        page.keyboard.press("Escape")
        time.sleep(0.3)
    except Exception:
        pass


def _solve_naukri_screening_form(page: Page, candidate: dict) -> list[str]:
    """
    Auto-detect and fill screening questionnaires and chatbot forms on Naukri:
    - Text inputs: CTC, Notice Period, Qualification, Experience, Location
    - Radio buttons: Work authorization, Relocation, Joining, Experience
    - Select dropdowns: Notice period, Education, Location
    """
    return page.evaluate(r"""c => {
        const logs = [];

        function setVal(el, val) {
            const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
            const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
            if (setter) setter.call(el, val);
            else el.value = val;
            el.dispatchEvent(new Event('input', { bubbles: true }));
            el.dispatchEvent(new Event('change', { bubbles: true }));
        }

        // 1. Text Inputs inside chatbot / questionnaire containers
        const inputs = document.querySelectorAll(
            '.chatbot_content input[type="text"], .chatbot_content input[type="number"], .chatbot_content textarea, ' +
            '.questContainer input[type="text"], .questContainer input[type="number"], .questContainer textarea, ' +
            'form[name="chatbotForm"] input, form[name="chatbotForm"] textarea, ' +
            '[class*="apply-dialog"] input, [class*="apply-dialog"] textarea, ' +
            '[class*="drawer"] input, [class*="drawer"] textarea, ' +
            '[role="dialog"] input, [role="dialog"] textarea'
        );

        for (const inp of inputs) {
            if (inp.disabled || inp.value.trim()) continue;

            // Find question label or container text
            let label = '';
            let p = inp.parentElement;
            for (let i = 0; i < 4 && p; i++) {
                const lbl = p.querySelector('label, [class*="label"], [class*="quest"], [class*="title"]');
                if (lbl && lbl !== inp && !lbl.querySelector('input')) {
                    label = lbl.innerText.toLowerCase();
                    break;
                }
                p = p.parentElement;
            }

            const name = (inp.name || '').toLowerCase();
            const placeholder = (inp.placeholder || '').toLowerCase();
            const ctx = `${label} ${name} ${placeholder}`;

            if (/first.*name|given.*name/i.test(ctx)) {
                const fname = c.first_name || (c.name ? c.name.split(' ')[0] : 'Abhishek');
                setVal(inp, fname);
                logs.push(`Filled First Name: ${fname}`);
            } else if (/last.*name|family.*name|surname/i.test(ctx)) {
                const parts = (c.name || 'Abhishek Kumar').split(' ');
                const lname = c.last_name || (parts.length > 1 ? parts[parts.length - 1] : 'Kumar');
                setVal(inp, lname);
                logs.push(`Filled Last Name: ${lname}`);
            } else if (/full.*name|candidate.*name|^name$/i.test(ctx) || (ctx.includes('name') && !ctx.includes('company') && !ctx.includes('user') && !ctx.includes('skill') && !ctx.includes('college'))) {
                setVal(inp, c.name || 'Abhishek Kumar');
                logs.push(`Filled Full Name: ${c.name || 'Abhishek Kumar'}`);
            } else if (/email|e-mail|mail/i.test(ctx)) {
                setVal(inp, c.email || 'candidate@example.com');
                logs.push(`Filled Email: ${c.email || 'candidate@example.com'}`);
            } else if (/phone|mobile|tel|contact/i.test(ctx)) {
                const mob = /digit|number|10/i.test(ctx) ? (c.mobile || '0000000000').replace(/\D/g, '').slice(-10) : (c.mobile || '+91-0000000000');
                setVal(inp, mob);
                logs.push(`Filled Phone: ${mob}`);
            } else if (/linkedin/i.test(ctx)) {
                setVal(inp, c.linkedin || 'https://www.linkedin.com/in/your-profile/');
                logs.push(`Filled LinkedIn: ${c.linkedin}`);
            } else if (/github|git/i.test(ctx)) {
                setVal(inp, c.github || 'https://github.com/abhish12345');
                logs.push(`Filled GitHub: ${c.github}`);
            } else if (/portfolio|website|link|url/i.test(ctx)) {
                setVal(inp, c.portfolio || 'https://your-portfolio.example.com/');
                logs.push(`Filled Portfolio: ${c.portfolio}`);
            } else if (/current.*(ctc|salary|package|comp)|present.*(ctc|salary)/i.test(ctx)) {
                const val = /in.*lakh|lpa/i.test(ctx) ? '5.19' : (c.current_ctc || '5.19 LPA');
                setVal(inp, val);
                logs.push(`Filled Current CTC: ${val}`);
            } else if (/expected.*(ctc|salary|package|comp)|desired.*(ctc|salary)/i.test(ctx)) {
                const val = /in.*lakh|lpa/i.test(ctx) ? '8.5' : (c.expected_ctc || '8.50 LPA');
                setVal(inp, val);
                logs.push(`Filled Expected CTC: ${val}`);
            } else if (/ctc|salary|compensation/i.test(ctx)) {
                setVal(inp, c.expected_ctc || '8.50 LPA');
                logs.push(`Filled Salary: ${c.expected_ctc}`);
            } else if (/notice|how.*soon|join|start.*date|availability/i.test(ctx)) {
                const val = /in.*days/i.test(ctx) ? '30' : (c.notice_period || '30 days');
                setVal(inp, val);
                logs.push(`Filled Notice Period: ${val}`);
            } else if (/(how.*many|how.*much|years?|yrs?|experience.*in|experience.*with|exp.*in)/i.test(ctx) && !/total.*exp|overall.*exp|relevant.*exp/i.test(ctx)) {
                const isCore = /computer vision|opencv|image processing|yolo|object detection|machine learning|deep learning|genai|generative ai|llm|rag|python|fastapi|cloud|deployment|aws|azure|gcp|docker|pytorch|tensorflow|mlops|\\bai\\b|\\bml\\b|\\bcv\\b|\\bnlp\\b/i.test(ctx);
                const yrVal = isCore ? '2.5' : '1.5';
                setVal(inp, yrVal);
                logs.push(`Filled Skill Experience: ${yrVal} for [${label || name}]`);
            } else if (/relevant.*(exp|year)/i.test(ctx)) {
                setVal(inp, '2');
                logs.push(`Filled Relevant Experience: 2 years`);
            } else if (/year|total.*exp|experience/i.test(ctx)) {
                setVal(inp, '2.5');
                logs.push(`Filled Total Experience: 2.5 years`);
            } else if (/qualification|degree|education|highest.*study|college/i.test(ctx)) {
                setVal(inp, c.highest_qualification || 'B.Tech in Electronics & Communication');
                logs.push(`Filled Qualification: ${c.highest_qualification}`);
            } else if (/current.*location|city|where.*located|based in/i.test(ctx)) {
                setVal(inp, c.current_location || 'Noida, UP');
                logs.push(`Filled Location: ${c.current_location}`);
            } else if (/offer.*hand|any.*offer|competing.*offer/i.test(ctx)) {
                setVal(inp, c.offers_in_hand || '1');
                logs.push(`Filled Offers in Hand: ${c.offers_in_hand}`);
            } else if (/project|achievement|describe|explain|why|interest|role|about/i.test(ctx)) {
                setVal(inp, "Passionate AI/ML engineer with 2.5+ years building and deploying scalable Python, PyTorch, and LLM applications.");
                logs.push(`Filled Project/Profile text for [${label || name}]`);
            } else if (/skill|tool|technolog|stack|framework/i.test(ctx)) {
                setVal(inp, c.skills || 'Python, Machine Learning, Deep Learning, PyTorch, LLMs, LangChain, FastAPI');
                logs.push(`Filled Skills for [${label || name}]`);
            } else if (/ex-employee|ex.*employee|former.*employee|past.*employee|ex-any|worked.*before|previously.*employed/i.test(ctx)) {
                setVal(inp, 'No');
                logs.push(`Filled Ex-employee: No`);
            } else if (/having.*pf|have.*pf|pf.*deduction|provident.*fund|\bpf\b|epf|uan/i.test(ctx)) {
                setVal(inp, 'Yes');
                logs.push(`Filled PF status: Yes`);
            } else {
                setVal(inp, 'Yes');
                logs.push(`Filled default 'Yes' for [${label || name}]`);
            }
        }

        // 2. Radio Groups
        const radioGroups = {};
        for (const r of document.querySelectorAll('.chatbot_content input[type="radio"], .questContainer input[type="radio"], [class*="drawer"] input[type="radio"], [role="dialog"] input[type="radio"], [class*="chatbot"] input[type="radio"]')) {
            if (!radioGroups[r.name]) radioGroups[r.name] = [];
            radioGroups[r.name].push(r);
        }
        for (const rname in radioGroups) {
            const group = radioGroups[rname];
            if (group.some(r => r.checked)) continue;

            // Find question text
            let qText = '';
            let p = group[0].parentElement;
            for (let i = 0; i < 4 && p; i++) {
                const heading = p.querySelector('label, [class*="quest"], [class*="title"]');
                if (heading && !heading.querySelector('input[type="radio"]')) {
                    qText = heading.innerText.toLowerCase();
                    break;
                }
                p = p.parentElement;
            }

            // Decide choice:
            // 30 Days / Immediate / Yes / No
            let target = 'yes';
            if (/previously|applied.*before|interviewed.*before|interviewed.*in|applied.*in|cooling|cool.*off|last.*6.*month/i.test(qText)) {
                target = 'no';
            } else if (/ex-employee|ex.*employee|former.*employee|past.*employee|ex-any|worked.*before|previously.*employed/i.test(qText)) {
                target = 'no';
            } else if (/bond|service.*agreement/i.test(qText)) {
                target = 'no';
            } else if (/having.*pf|have.*pf|pf.*deduction|provident.*fund|\bpf\b|epf|uan/i.test(qText)) {
                target = 'yes';
            } else if (/notice/i.test(qText)) {
                target = '30';
            }

            let chosen = null;
            for (const r of group) {
                const lbl = (r.closest('label') || r.parentElement)?.innerText.toLowerCase() || '';
                if (target === 'no' && (lbl.includes('no') || lbl.includes('never') || lbl.includes('not applied') || lbl.includes('first time'))) {
                    chosen = r;
                    break;
                } else if (target === '30' && (lbl.includes('30') || lbl.includes('1 month') || lbl.includes('immediate') || lbl.includes('15'))) {
                    chosen = r;
                    break;
                } else if (target === 'yes' && lbl.includes('yes')) {
                    chosen = r;
                    break;
                }
            }
            if (!chosen) chosen = group[0];

            try { (chosen.closest('label') || chosen).click(); } catch (e) {}
            chosen.checked = true;
            chosen.dispatchEvent(new Event('change', { bubbles: true }));
            logs.push(`Selected radio '${target}' for [${qText.substring(0, 30)}...]`);
        }

        // 3. Dropdowns
        for (const sel of document.querySelectorAll('.chatbot_content select, .questContainer select, [class*="drawer"] select, [role="dialog"] select, [class*="chatbot"] select')) {
            if (sel.value && sel.selectedIndex > 0) continue;
            let chosenIndex = -1;
            for (let i = 1; i < sel.options.length; i++) {
                const optText = (sel.options[i].text || '').toLowerCase();
                if (/30.*days|1.*month|immediate|0.*days|15.*days|b\.tech|bachelor|engineering|noida|delhi|yes/i.test(optText)) {
                    chosenIndex = i;
                    break;
                }
            }
            if (chosenIndex === -1 && sel.options.length > 1) chosenIndex = 1;
            if (chosenIndex > 0) {
                sel.selectedIndex = chosenIndex;
                sel.dispatchEvent(new Event('change', { bubbles: true }));
                logs.push(`Selected dropdown '${sel.options[chosenIndex].text.trim()}'`);
            }
        }

        return logs;
    }""", candidate)


def _check_naukri_limit_reached(page: Page) -> tuple[bool, str]:
    """
    Check if Naukri's daily application limit or form fill limit has been exceeded.
    Returns (is_limited, reason_message).
    """
    limit_selectors = [
        "div:has-text('daily quota')",
        "div:has-text('quota is expired')",
        "div:has-text('quota expired')",
        "div:has-text('daily application limit')",
        "div:has-text('maximum application limit')",
        "div:has-text('quota exhausted')",
        "div:has-text('quota exceeded')",
        "div:has-text('limit exceeded')",
        "div:has-text('limit reached')",
        "div:has-text('form fill limit')",
        "div:has-text('daily limit')",
        "div:has-text('reached your daily')",
        "div:has-text('exceeded your daily')",
        "div:has-text('exceeded the maximum')",
        "div:has-text('apply limit exceeded')",
        "p:has-text('daily quota')",
        "p:has-text('quota is expired')",
        "p:has-text('daily application limit')",
        "p:has-text('limit exceeded')",
        "p:has-text('reached your daily')",
        "span:has-text('daily quota')",
        "span:has-text('quota is expired')",
        "span:has-text('daily application limit')",
        "span:has-text('limit exceeded')",
        ".apply-message:has-text('quota')",
        ".apply-message:has-text('limit')",
        "[class*='limit-exceeded']",
        "[class*='limitExceeded']",
        "[class*='quota-exhausted']",
        "[class*='daily-limit']",
    ]

    for sel in limit_selectors:
        try:
            el = page.query_selector(sel)
            if el and el.is_visible():
                txt = el.inner_text().strip()
                if txt and len(txt) < 200:
                    return True, f"Naukri application limit reached: {txt}"
                return True, "Daily apply / form fill limit reached on Naukri"
        except Exception:
            pass

    # Check chatbot messages, apply-message banners, and notification containers
    try:
        bot_msgs = page.query_selector_all(
            ".chatbot_Drawer .botMsg, .botMsg, .apply-message, "
            "[class*='bot-message'], [class*='server-err'], .toast, .err-msg"
        )
        for bm in bot_msgs:
            if bm.is_visible():
                txt = bm.inner_text().strip().lower()
                if any(w in txt for w in [
                    "daily quota", "quota is expired", "quota expired", "quota has expired",
                    "limit exceeded", "limit reached", "daily limit", "daily application limit",
                    "quota exhausted", "quota exceeded", "form fill limit", "reached your daily",
                    "maximum application limit", "exceeded your daily", "apply limit"
                ]):
                    return True, f"Naukri screening bot limit reached: {bm.inner_text().strip()}"
    except Exception:
        pass

    # Check entire page text for explicit limit phrases
    try:
        body_text = page.inner_text("body").lower()
        limit_phrases = [
            "your daily quota is expired",
            "daily quota is expired",
            "daily quota has expired",
            "daily quota expired",
            "quota is expired",
            "quota expired",
            "daily application limit reached",
            "daily application limit exceeded",
            "you have reached your daily",
            "you have exceeded your daily",
            "maximum application limit reached",
            "form fill limit exceeded",
            "daily apply limit exceeded",
            "application quota exhausted",
            "application limit exceeded",
        ]
        for phrase in limit_phrases:
            if phrase in body_text:
                return True, f"Naukri application limit exceeded: {phrase.title()}"
    except Exception:
        pass

    return False, ""


def auto_apply_to_job(page: Page, job: dict, candidate: dict, ollama_base: str = "", ollama_model: str = "") -> dict:
    """
    Apply to a Naukri job:
    1. Checks if already applied or external ATS.
    2. Clicks Apply.
    3. Handles screening chatbot / questionnaire with Ollama AI (graceful fallback).
    4. Confirms application.
    """
    result = {
        "job_id":      job.get("job_id", ""),
        "title":       job.get("title", ""),
        "company":     job.get("company", ""),
        "apply_url":   job.get("apply_url", ""),
        "status":      "failed",
        "message":     "",
        "is_external": False,
    }

    try:
        url = job.get("apply_url", "")
        if not url:
            result["message"] = "No apply URL"
            return result

        page.goto(url, wait_until="domcontentloaded", timeout=35000)
        time.sleep(random.uniform(2.0, 3.0))

        # Check if daily application limit is reached on page
        is_limited, limit_reason = _check_naukri_limit_reached(page)
        if is_limited:
            result["status"]  = "limit_reached"
            result["message"] = limit_reason
            return result

        # Extract full job description and recruiter contact details from page
        try:
            desc_el = page.query_selector(
                ".styles_job-desc-container__txpYf, .dang-inner-html, [class*='job-desc'], .job-desc"
            )
            full_desc = desc_el.inner_text().strip() if desc_el else ""
            result["description"] = full_desc

            body_text = page.inner_text("body")
            result["emails"] = extract_emails_from_text(body_text)
        except Exception:
            pass

        # Check if already applied
        is_already_applied = False
        for b in page.query_selector_all("button, [class*='already-applied'], [class*='applied-button'], [class*='applied-status'], [class*='applied-tag']"):
            txt = b.inner_text().strip().lower()
            if txt in ("applied", "already applied") or txt.startswith("applied on") or "already applied" in txt:
                is_already_applied = True
                break
        if not is_already_applied:
            already_el = page.query_selector(
                "[class*='already-applied'], "
                "[class*='applied-status'], "
                "[class*='applied-tag'], "
                "div:has-text('You have already applied'), "
                "div:has-text('You applied on'), "
                "div:has-text('Applied on'), "
                "span:has-text('Applied on'), "
                "span:has-text('Already Applied'), "
                "span:has-text('Applied')"
            )
            if already_el:
                is_already_applied = True

        if is_already_applied:
            result["status"]  = "already_applied"
            result["message"] = "Already applied to this job"
            return result

        # Check if expired / closed
        closed = page.query_selector(
            "div:has-text('This job is no longer active'), "
            "div:has-text('Job has expired'), "
            "span:has-text('Job Expired')"
        )
        if closed:
            result["status"]  = "closed"
            result["message"] = "Job has expired / no longer active"
            return result

        # Check for External ATS button
        external_btn = page.query_selector(
            "button:has-text('Apply on company site'), "
            "a:has-text('Apply on company site'), "
            "[class*='company-site-button']"
        )
        if external_btn:
            result["status"]      = "external_ats"
            result["is_external"] = True
            result["message"]     = "External ATS (Company site apply)"
            return result

        # Find Native Apply button (must strictly be a BUTTON element, never a container)
        apply_btn = page.query_selector("button#apply-button:not([disabled]), button.apply-button:not([disabled])")
        if not apply_btn:
            for b in page.query_selector_all("button:not([disabled])"):
                txt = b.inner_text().strip().lower()
                if "applied" in txt or "save" in txt:
                    continue
                if "apply" in txt:
                    apply_btn = b
                    break

        if not apply_btn:
            result["message"] = "Apply button not found on page"
            return result

        # Scroll into view and click
        apply_btn.scroll_into_view_if_needed()
        time.sleep(0.5)
        try:
            apply_btn.click(timeout=3000)
        except Exception:
            _js_click_el(page, apply_btn)
        time.sleep(random.uniform(2.5, 3.5))

        # 1. Check FIRST if daily application / quota / form fill limit is reached
        is_limited, limit_reason = _check_naukri_limit_reached(page)
        if is_limited:
            result["status"]  = "limit_reached"
            result["message"] = limit_reason
            return result

        # 2. Check if 1-Click Success occurred immediately
        # (Naukri replaces the apply button with <span class="already-applied">Applied</span>)
        for el in page.query_selector_all(".already-applied, [class*='already-applied']"):
            txt = el.inner_text().strip().lower()
            if txt in ("applied", "already applied"):
                result["status"]  = "applied"
                result["message"] = "Applied successfully via 1-click apply"
                return result

        success_msg = page.query_selector(
            "[class*='success-msg'], "
            "div:has-text('Successfully applied'), "
            "div:has-text('Application sent'), "
            "div:has-text('Applied successfully')"
        )
        if not success_msg:
            msg_banner = page.query_selector(".apply-message")
            if msg_banner and msg_banner.is_visible():
                b_txt = msg_banner.inner_text().strip().lower()
                if any(ok in b_txt for ok in ("successfully", "application sent", "applied")) and not any(
                    bad in b_txt for bad in ("limit", "quota", "expired", "exceeded", "error", "fail")
                ):
                    success_msg = msg_banner
        if success_msg:
            result["status"]  = "applied"
            result["message"] = "Applied successfully via 1-click apply"
            return result

        # Check if Screening Questionnaire or Chatbot opened
        chatbot = page.query_selector(
            ".chatbot_Drawer, .chatbot_content, .chatbot_MessageContainer, "
            ".questContainer, form[name='chatbotForm'], [class*='apply-dialog']"
        )

        chatbot_solved = False
        if chatbot:
            print("[Naukri Apply] 📝 Screening questionnaire detected — solving answers...")
            last_q = ""
            repeat_q_count = 0
            for turn in range(15):
                drawer = page.query_selector(".chatbot_Drawer, .chatbot_content, .questContainer, form[name='chatbotForm']")
                if not drawer or not drawer.is_visible():
                    if turn > 0:
                        chatbot_solved = True
                    break

                # Check if limit reached during screening form
                is_limited, limit_reason = _check_naukri_limit_reached(page)
                if is_limited:
                    result["status"]  = "limit_reached"
                    result["message"] = limit_reason
                    _close_any_modal(page)
                    return result

                # Check what question was asked by the chatbot
                bot_msgs = page.query_selector_all(".chatbot_Drawer .botMsg, .botMsg, [class*='quest-text'], [class*='question-text']")
                latest_q = bot_msgs[-1].inner_text().strip() if bot_msgs else ""
                if latest_q and latest_q == last_q:
                    repeat_q_count += 1
                    if repeat_q_count >= 2:
                        print("[Naukri Apply] ⚠️ Chatbot stuck on repeated question — stopping retry loop")
                        break
                else:
                    last_q = latest_q
                    repeat_q_count = 0

                # Check if completion message
                if any(w in latest_q.lower() for w in ["successfully applied", "application sent", "applied successfully", "thank you for applying"]):
                    chatbot_solved = True
                    break

                # 1. Answer Radio options if present
                radios = page.query_selector_all(".chatbot_Drawer .ssrc__label, .chatbot_Drawer label, .questContainer input[type='radio']")
                if radios:
                    chosen = None
                    q_bot_lower = latest_q.lower()
                    if any(w in q_bot_lower for w in [
                        "previously", "applied before", "interviewed", "last 6 months", "cooling",
                        "bond", "service agreement", "ex-employee", "ex employee", "former employee",
                        "past employee", "ex-any", "worked here before", "worked before", "worked with us",
                        "work permit", "visa sponsorship", "require sponsorship",
                        "partner or customer", "currently employed by", "employed by a",
                    ]):
                        chosen = page.query_selector(
                            ".chatbot_Drawer .ssrc__label:has-text('No'), .chatbot_Drawer label:has-text('No'), "
                            ".chatbot_Drawer .ssrc__label:has-text('None'), .chatbot_Drawer label:has-text('None')"
                        )
                    elif any(w in q_bot_lower for w in ["having pf", "have pf", "provident fund", "pf deduction", "epf", "uan"]):
                        chosen = page.query_selector(
                            ".chatbot_Drawer .ssrc__label:has-text('Yes'), .chatbot_Drawer label:has-text('Yes')"
                        )
                    elif any(w in q_bot_lower for w in ["current ctc", "current salary", "present ctc", "current compensation"]):
                        for pat in ["5.19", "5 - 6", "5-6", "5 to 6", "4 - 6", "4-6", "3 - 6", "3-6", "300000 - 600000", "300000-600000", "500000", "5 lac", "5 lpa"]:
                            chosen = next((r for r in radios if pat in r.inner_text().lower() and "50000 -" not in r.inner_text().lower() and "less than" not in r.inner_text().lower()), None)
                            if chosen:
                                break
                    elif any(w in q_bot_lower for w in ["expected ctc", "expected salary", "desired ctc", "expected compensation"]):
                        for pat in ["8.5", "8 - 10", "8-10", "8 to 10", "7 - 10", "7-10", "6 - 10", "6-10", "8 lac", "8 lpa", "9", "8"]:
                            chosen = next((r for r in radios if pat in r.inner_text().lower()), None)
                            if chosen:
                                break
                    elif any(w in q_bot_lower for w in ["qualification", "highest education", "degree"]):
                        for pat in ["b.tech", "btech", "b.e", "bachelor", "graduate", "engineering"]:
                            chosen = next((r for r in radios if pat in r.inner_text().lower()), None)
                            if chosen:
                                break
                    elif any(w in q_bot_lower for w in ["notice", "joining"]):
                        chosen = page.query_selector(
                            ".chatbot_Drawer .ssrc__label:has-text('30'), .chatbot_Drawer label:has-text('30'), "
                            ".chatbot_Drawer .ssrc__label:has-text('1 Month'), .chatbot_Drawer label:has-text('1 Month'), "
                            ".chatbot_Drawer .ssrc__label:has-text('Immediate'), .chatbot_Drawer label:has-text('Immediate')"
                        )
                    else:
                        skill_yrs = _resolve_skill_experience(q_bot_lower)
                        if skill_yrs == "2.5":
                            for pat in ["2.5", "2 - 3", "2-3", "2 to 3", "1 - 3", "1-3", "2+", "2 year", "3 year", "2", "3"]:
                                chosen = next((r for r in radios if pat in r.inner_text().lower()), None)
                                if chosen:
                                    break
                        elif skill_yrs == "1.5":
                            for pat in ["1.5", "1 - 2", "1-2", "1 to 2", "1 - 3", "1-3", "1+", "1 year", "2 year", "1", "2"]:
                                chosen = next((r for r in radios if pat in r.inner_text().lower()), None)
                                if chosen:
                                    break
                    if not chosen:
                        chosen = page.query_selector(".chatbot_Drawer .ssrc__label:has-text('Yes'), .chatbot_Drawer label:has-text('Yes')")
                    if not chosen and radios:
                        # Avoid auto-selecting 'No experience' or 'Less than 50000' when better options exist
                        chosen = next(
                            (r for r in radios if not any(bad in r.inner_text().lower() for bad in ("no experience", "0 year", "less than 50000"))),
                            radios[0],
                        )
                    if chosen:
                        try:
                            chosen_text = chosen.inner_text().strip()
                        except Exception:
                            chosen_text = "selected"
                        already_checked = False
                        try:
                            already_checked = bool(chosen.evaluate(
                                "el => { const i = el.matches('input') ? el : el.querySelector('input') || document.getElementById(el.getAttribute('for') || ''); return !!(i && i.checked); }"
                            ))
                        except Exception:
                            pass
                        if not already_checked:
                            try:
                                chosen.click(timeout=1500)
                            except Exception:
                                _js_click_el(page, chosen)
                            log_qa_entry("naukri", job, latest_q, chosen_text, field_type="chatbot_radio", solver="rule")
                        time.sleep(0.8)

                # 2. Answer text inputs inside chatbot using Ollama AI with intelligent fallback
                text_input = page.query_selector(
                    ".chatbot_Drawer .textArea[contenteditable='true'], "
                    ".chatbot_Drawer input[type='text'], .chatbot_Drawer textarea, "
                    ".questContainer input[type='text'], .questContainer textarea"
                )
                if text_input and text_input.is_visible():
                    try:
                        ai_answer = generate_ai_screening_answer(
                            question=latest_q,
                            candidate=candidate,
                            job=job,
                            ollama_base=ollama_base,
                            ollama_model=ollama_model
                        )
                        print(f"[Naukri Apply] 🤖 Screening Answer ({'AI' if ollama_base else 'Profile'}): \"{ai_answer}\"")
                        log_qa_entry("naukri", job, latest_q, ai_answer, field_type="chatbot_text", solver="ai" if ollama_base else "rule")
                        text_input.click()
                        time.sleep(0.3)
                        page.keyboard.type(ai_answer, delay=15)
                        time.sleep(0.8)
                    except Exception as err:
                        print(f"[Naukri Apply] ⚠️ Error typing answer: {err}")

                # Also run general form solver for static inputs if any
                form_logs = _solve_naukri_screening_form(page, candidate)
                for fl in form_logs:
                    print(f"[Naukri Apply] 📝 {fl}")
                    log_qa_entry("naukri", job, fl, fl, field_type="dom_form", solver="dom")

                # 3. Click Send / Save button
                send_btn = page.query_selector(
                    ".chatbot_Drawer .sendMsg, .chatbot_Drawer .send, "
                    ".chatbot_Drawer button:has-text('Save'), .chatbot_Drawer button:has-text('Submit'), "
                    ".chatbot_content button:has-text('Submit'), .chatbot_content button:has-text('Save and Apply'), "
                    ".chatbot_content button:has-text('Next'), form[name='chatbotForm'] button[type='submit']"
                )
                if send_btn:
                    try:
                        send_btn.click(timeout=2000)
                    except Exception:
                        _js_click_el(page, send_btn)
                    time.sleep(random.uniform(2.5, 3.5))

                # Check if limit exceeded after sending answer
                is_limited, limit_reason = _check_naukri_limit_reached(page)
                if is_limited:
                    result["status"]  = "limit_reached"
                    result["message"] = limit_reason
                    _close_any_modal(page)
                    return result

                # Check if succeeded
                confirmed = False
                for b in page.query_selector_all(".already-applied, [class*='already-applied']"):
                    if "applied" in b.inner_text().strip().lower():
                        confirmed = True
                        break
                if not confirmed:
                    confirmed = page.query_selector(
                        ".apply-message, div:has-text('Successfully applied'), "
                        "div:has-text('Application sent')"
                    )
                if confirmed:
                    chatbot_solved = True
                    break

        # Final verification
        post_applied = False
        for b in page.query_selector_all(".already-applied, [class*='already-applied']"):
            if "applied" in b.inner_text().strip().lower():
                post_applied = True
                break

        if not post_applied:
            post_applied = page.query_selector(
                "div:has-text('Successfully applied'), "
                "div:has-text('Application sent')"
            )

        # Check if an unclicked Apply button is still present
        apply_btn_still_there = page.query_selector("button#apply-button:not([disabled]), button.apply-button:not([disabled])")
        if not apply_btn_still_there:
            for b in page.query_selector_all("button:not([disabled])"):
                txt = b.inner_text().strip().lower()
                if "applied" in txt or "save" in txt:
                    continue
                if "apply" in txt:
                    apply_btn_still_there = b
                    break

        # Check if daily limit reached before marking failure
        is_limited, limit_reason = _check_naukri_limit_reached(page)
        if is_limited:
            result["status"]  = "limit_reached"
            result["message"] = limit_reason
            return result

        if post_applied or success_msg:
            result["status"]  = "applied"
            result["message"] = "Successfully applied via Naukri"
        elif chatbot_solved:
            result["status"]  = "applied"
            result["message"] = "Application submitted via screening chatbot"
        elif not apply_btn_still_there:
            result["status"]  = "applied"
            result["message"] = "Application submitted"
        else:
            result["status"]  = "failed"
            result["message"] = "Application incomplete — screening questions required manual response"

    except Exception as e:
        is_limited, limit_reason = _check_naukri_limit_reached(page)
        if is_limited:
            result["status"]  = "limit_reached"
            result["message"] = limit_reason
            return result
        result["status"]  = "failed"
        result["message"] = str(e)[:200]
        _close_any_modal(page)
    finally:
        update_job_qa_status("naukri", job.get("job_id", ""), result["status"])

    return result
