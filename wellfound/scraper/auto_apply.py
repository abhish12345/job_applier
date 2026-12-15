"""
wellfound/scraper/auto_apply.py
Automates the Wellfound native "Apply" button + modal submission.

Key Features:
1. Waits for React to mount the Apply button.
2. Detects and dismisses any blocking modal/overlay before and after actions.
3. React modal overlay intercepts pointer events, so we use
   JavaScript element.click() / dispatchEvent instead of Playwright .click()
   to bypass overlay blocking.
4. Detects ineligibility early:
   - Visa sponsorship not offered & candidate outside country
   - Location / timezone restrictions
   - Form submit button disabled by Wellfound
5. Handles custom screening questions inside the modal:
   - Textareas: Tailored pitch / intro note / 'Why us' answers
   - Text inputs: Phone, LinkedIn, GitHub, Portfolio, Salary, Experience
   - Radio buttons: Work auth (Yes), Sponsorship required (No), Relocation (Yes)
   - Checkboxes: Terms / consent acknowledgments
6. Accurate success verification:
   - Success = Modal closes OR confirmation text ('Application sent') OR main page 'Applied'
   - Clean dismissal: Uses 'Escape' key and close buttons so next job starts cleanly
"""

import sys
import re
import time
import random
import json
from pathlib import Path
import requests
from utils.qa_logger import log_qa_entry, update_job_qa_status
from playwright.sync_api import Page

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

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
            f"Current Location: {profile.get('current_location', 'Uttar Pradesh, India')} (Relocation: Ready and willing to relocate, Work Mode: Open to WFO/Hybrid)",
            f"Company History: Never previously applied or interviewed with the company",
            f"Walk-in / In-Person Interview: Ready and available to attend walk-in drive in person",
            f"Service Bond: No, not open to service agreement bonds",
            f"Shift Flexibility: Yes, comfortable in flexible shifts | Weekend Support: Yes, available for on-call",
            f"Education: {profile.get('highest_qualification', 'B.Tech in Electronics & Communication')} (Graduated: {profile.get('graduation_year', '2024')}, Backlogs: None)",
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


def _resolve_skill_experience(q_lower: str) -> str | None:
    """
    Return '2.5' for Computer Vision / Image Processing / AI / ML / Python / Cloud Deployment,
    or '1.5' for any other skill when asked for years/experience duration.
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
    core_phrases = [
        "computer vision", "opencv", "image processing", "yolo", "object detection", "segmentation",
        "machine learning", "deep learning", "artificial intelligence", "generative ai", "genai",
        "llm", "rag", "retrieval augmented generation", "langchain", "llamaindex", "transformers", "huggingface", "pytorch",
        "tensorflow", "scikit-learn", "data science", "data scientist", "neural network", "image and video", "video data", "temporal model", "agentic", "model context protocol",
        "python", "fastapi", "fast api", "flask", "django", "cloud", "deployment", "aws", "azure",
        "gcp", "docker", "kubernetes", "mlops", "ci/cd", "databricks", "pyspark", "sql", "mongodb",
    ]
    is_core = any(p in q_lower for p in core_phrases) or any(
        re.search(r"\b" + re.escape(tok) + r"\b", q_lower) for tok in ["ai", "ml", "cv", "dl", "nlp", "ocr", "mcp"]
    )
    return "2.5" if is_core else "1.5"


def _word_based_screening_answer(clean_q: str, candidate: dict, job: dict) -> str:
    """
    Deterministic word-based screening answer engine (used directly and as safe fallback).
    Evaluates screening_qa.json rules first, then core candidate rules and tech rules.
    """
    q_lower = clean_q.lower()
    skill_yrs = _resolve_skill_experience(q_lower)
    if skill_yrs is not None:
        return skill_yrs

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
        mob = str(candidate.get("mobile", candidate.get("phone", "+910000000000")))
        digits = re.sub(r"\D", "", mob)
        local_10 = digits[-10:] if len(digits) >= 10 else digits
        if any(w in q_lower for w in ["digit", "10", "without country", "no country"]):
            return local_10
        return f"+91{local_10}" if local_10 else re.sub(r"[\s-]+", "", mob)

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
    if any(k in q_lower for k in ["expected ctc", "desired ctc", "expected salary", "desired salary", "expected package"]):
        if any(w in q_lower for w in ["lakh", "number", "in lpa"]):
            return "8.50"
        return candidate.get("expected_ctc", "8.50 LPA")
    if any(k in q_lower for k in ["current ctc", "present ctc", "current salary", "present salary", "current package", "fixed ctc"]):
        if any(w in q_lower for w in ["lakh", "number", "in lpa"]):
            return "5.19"
        return candidate.get("current_ctc", "5.19 LPA")

    # 8. Relocation & Work Mode
    if any(k in q_lower for k in ["relocate", "relocation", "willing to move", "ready to relocate", "open to relocate"]):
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
    if any(k in q_lower for k in ["current location", "where are you located", "where do you live", "currently live", "based in", "city", "residence", "staying"]):
        return candidate.get("current_location", "Uttar Pradesh, India")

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


def _js_click_el(page: Page, element) -> None:
    """Click a Playwright element handle via JavaScript — bypasses overlay."""
    try:
        element.evaluate("""el => {
            try { el.click(); } catch (e) {}
            el.dispatchEvent(new MouseEvent('click', {bubbles: true, cancelable: true, view: window}));
        }""")
    except Exception:
        pass


def _close_any_blocking_modal(page: Page):
    """Dismiss any modal or overlay via Escape key and close buttons."""
    try:
        page.keyboard.press("Escape")
        time.sleep(0.4)
    except Exception:
        pass

    try:
        close_btns = page.query_selector_all(
            "button[aria-label='Close'], "
            "button[aria-label='Dismiss'], "
            "button:has-text('Cancel'), "
            "[class*='close-button'], "
            "[class*='modal-close']"
        )
        for btn in close_btns:
            try:
                _js_click_el(page, btn)
                time.sleep(0.2)
            except Exception:
                pass
    except Exception:
        pass


def _generate_intro_note(job: dict, your_name: str, your_role: str,
                          your_skills: str, your_exp: str,
                          ollama_base: str, ollama_model: str,
                          max_words: int = 80) -> str:
    """Generate a short, proof-driven AI intro note for the Wellfound apply modal."""
    try:
        prompt = (
            f"You are {your_name}, an {your_role} with {your_exp} of experience.\n"
            f"Core competencies: {your_skills}\n"
            "Proven highlights: Built production end-to-end LLM & RAG pipelines (LangChain, vector embeddings), "
            "trained/fine-tuned PyTorch models, and deployed FastAPI + Docker microservices. "
            "Serving notice / available to join within 30 days.\n\n"
            f"Write a SHORT (under {max_words} words), confident, direct intro note "
            f"for '{job.get('title', 'this role')}' at '{job.get('company', 'this company')}'.\n"
            f"Job context:\n{job.get('description', '')[:500]}\n\n"
            "Note: 2-3 punchy sentences only. No greetings, no sign-off. "
            "Connect your relevant ML/LLM/FastAPI production work directly to their stack and mention quick joining availability."
        )
        resp = requests.post(
            f"{ollama_base}/api/generate",
            json={"model": ollama_model, "prompt": prompt,
                  "stream": False, "options": {"num_predict": 150}},
            timeout=15,
        )
        text = (resp.json().get("response") or "").strip()
        if text:
            return text
    except Exception:
        pass

    # Fallback
    return (
        f"I'm an {your_role} with {your_exp} of hands-on experience in "
        f"{your_skills[:80]}. My background aligns well with what your team is building. "
        f"Happy to discuss further."
    )


def _generate_ai_screening_answer(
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

    skill_yrs = _resolve_skill_experience(clean_q.lower())
    if skill_yrs is not None:
        return skill_yrs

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
                if answer and not any(neg in answer.lower() for neg in negative_phrases):
                    return answer
        except Exception:
            # Model offline, timeout, or network error -> seamlessly fall back to word-based engine
            pass

    # Step 2: Fallback to deterministic word-based handling
    return _word_based_screening_answer(clean_q, candidate, job)


def _extract_custom_modal_questions(modal) -> list[dict]:
    """
    Extract open-ended custom textarea / unmatched text input questions from the modal
    so they can be answered dynamically by the AI screening engine before form fill.
    """
    try:
        return modal.evaluate("""m => {
            const qs = [];
            function getLabel(el) {
                if (el.id) {
                    try {
                        const l = m.querySelector(`label[for="${CSS.escape ? CSS.escape(el.id) : el.id}"]`);
                        if (l) return l.innerText.trim();
                    } catch (e) {}
                }
                const aria = el.getAttribute('aria-labelledby');
                if (aria) {
                    const l = document.getElementById(aria);
                    if (l) return l.innerText.trim();
                }
                const parentLabel = el.closest('label');
                if (parentLabel) {
                    const clone = parentLabel.cloneNode(true);
                    for (const sub of clone.querySelectorAll('input, select, textarea, button, .select__control')) sub.remove();
                    const text = clone.innerText.trim();
                    if (text) return text.split('\\n')[0].trim();
                }
                let curr = el.parentElement;
                for (let i = 0; i < 5 && curr && curr !== m; i++) {
                    const header = curr.querySelector('label, [class*="label"], [class*="title"], [class*="header"], legend, h3, h4, p, [class*="font-medium"]');
                    if (header) {
                        const clone = header.cloneNode(true);
                        for (const sub of clone.querySelectorAll('input, select, textarea, button, .select__control')) sub.remove();
                        const text = clone.innerText.trim();
                        if (text && text.length > 1 && !/^(yes|no)$/i.test(text)) {
                            return text.split('\\n')[0].trim();
                        }
                    }
                    curr = curr.parentElement;
                }
                return (el.name || el.placeholder || '').trim();
            }

            // Custom textareas (skip generic cover letter / hiring contact note)
            for (const ta of m.querySelectorAll('textarea')) {
                if (ta.value.trim() || ta.disabled) continue;
                const label = getLabel(ta);
                const key = (ta.name || ta.id || label || '').trim();
                const ctx = `${label} ${ta.name || ''} ${ta.placeholder || ''}`.toLowerCase();
                const isGenericNote = /cover letter|your hiring contact|let them know why you are a good fit/i.test(ctx);
                if (key && label.length > 15 && !isGenericNote) {
                    qs.push({ key, question: label, is_number: false });
                }
            }

            // Unmatched text / number inputs
            const knownRe = /first.*name|given.*name|last.*name|family.*name|surname|full.*legal.*name|full.*name|^name$|email|e-mail|mail|phone|mobile|tel|contact|street|address|city|state|province|country|zip|postal|linkedin|github|git|website|portfolio|link|url|ctc|salary|comp|package|notice|how.*soon|join|start.*date|availability|relevant.*(exp|year)|year.*(exp|experience)|total.*exp|how.*many.*year|how.*are.*you.*using.*ai|ai.*in.*your.*current.*role|qualification|degree|education|college|university|highest.*study|graduat|current.*location|where.*located|where.*live|currently.*live|residence|based in|living in|offer.*hand|any.*offer|competing.*offer|other.*offer|certif|course|training|why.*(join|us|company)|reason.*interest|project|achievement|describe|explain|skill|tech|tool|stack|ex-employee|ex.*employee|former.*employee|past.*employee|worked.*before|previously.*employed|having.*pf|have.*pf|pf.*deduction|provident.*fund|\\bpf\\b|epf|uan/i;
            for (const inp of m.querySelectorAll('input[type="text"], input[type="tel"], input[type="url"], input[type="number"], input:not([type])')) {
                if (inp.disabled || inp.value.trim() || inp.closest('.select__control')) continue;
                const label = getLabel(inp);
                const key = (inp.name || inp.id || label || '').trim();
                const ctx = `${label} ${inp.name || ''} ${inp.placeholder || ''}`.toLowerCase();
                if (key && label.length > 4 && !knownRe.test(ctx)) {
                    qs.push({ key, question: label, is_number: inp.type === 'number' });
                }
            }
            return qs;
        }""")
    except Exception:
        return []


def _handle_screening_questions(modal, candidate: dict) -> list[str]:
    """
    Auto-detect and fill screening questions inside Wellfound apply modal:
    - Textareas: pitch / intro note / 'why us' note
    - React-Select Dropdowns: State, clearance, export compliance, pronouns, etc.
    - Native Select Dropdowns
    - Text / Tel / URL / Number inputs: Phone, Name, Address, City, Zip, LinkedIn, Salary, Experience, AI description
    - Radio buttons: Hybrid (Yes), Work auth (Yes), Visa sponsorship (No), Ex-employee (No), Relocation (Yes)
    - Checkboxes: Multi-option (None selected), Consent / terms
    """
    return modal.evaluate("""(m, c) => {
        const logs = [];

        function setVal(el, val) {
            const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
            const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
            if (setter) setter.call(el, val);
            else el.value = val;
            el.dispatchEvent(new Event('input', { bubbles: true }));
            el.dispatchEvent(new Event('change', { bubbles: true }));
        }

        function getLabel(el) {
            if (el.id) {
                const l = m.querySelector(`label[for="${CSS.escape ? CSS.escape(el.id) : el.id}"]`);
                if (l) return l.innerText.trim();
            }
            const aria = el.getAttribute('aria-labelledby');
            if (aria) {
                const l = document.getElementById(aria);
                if (l) return l.innerText.trim();
            }
            const parentLabel = el.closest('label');
            if (parentLabel) {
                const clone = parentLabel.cloneNode(true);
                for (const sub of clone.querySelectorAll('input, select, textarea, button, .select__control')) sub.remove();
                const text = clone.innerText.trim();
                if (text) return text.split('\\n')[0].trim();
            }
            let curr = el.parentElement;
            for (let i = 0; i < 5 && curr && curr !== m; i++) {
                const header = curr.querySelector('label, [class*="label"], [class*="title"], [class*="header"], legend, h3, h4, p, [class*="font-medium"]');
                if (header) {
                    const clone = header.cloneNode(true);
                    for (const sub of clone.querySelectorAll('input, select, textarea, button, .select__control')) sub.remove();
                    const text = clone.innerText.trim();
                    if (text && text.length > 1 && !/^(yes|no)$/i.test(text)) {
                        return text.split('\\n')[0].trim();
                    }
                }
                curr = curr.parentElement;
            }
            return (el.name || el.placeholder || '').trim();
        }

        // 1. Textareas (AI custom answers / intro note / cover letter / 'why this company')
        const textareas = m.querySelectorAll('textarea');
        for (const ta of textareas) {
            if (!ta.value.trim() && !ta.disabled) {
                const label = getLabel(ta);
                const fieldKey = (ta.name || ta.id || label || '').trim();
                const taCtx = `${label} ${ta.name || ''} ${ta.placeholder || ''} ${ta.id || ''}`.toLowerCase();
                if (c.ai_answers && fieldKey && c.ai_answers[fieldKey]) {
                    setVal(ta, c.ai_answers[fieldKey]);
                    logs.push(`Filled AI textarea [${label.substring(0, 30) || fieldKey.substring(0, 20)}]`);
                } else if (/why|reason|interest/i.test(taCtx)) {
                    setVal(ta, c.why_company || `Passionate about deploying scalable ML/AI models with hands-on expertise in ${c.role || 'AI/ML'}.`);
                    logs.push(`Filled textarea [${label.substring(0, 30) || 'why us'}]`);
                } else if (/project|achievement|describe/i.test(taCtx)) {
                    setVal(ta, c.project_desc || 'Built end-to-end ML, RAG, and LLM applications using Python, PyTorch, Docker, and FastAPI.');
                    logs.push(`Filled textarea [${label.substring(0, 30) || 'project'}]`);
                } else {
                    setVal(ta, c.intro_note || `I am an ${c.role} with hands-on experience building ML pipelines and deploying scalable models. Excited to contribute to this team.`);
                    logs.push(`Filled textarea [${label.substring(0, 30) || ta.name || 'note'}]`);
                }
            }
        }

        // 2. React-Select Dropdowns (State, clearance, export laws, pronouns, location, etc.)
        const controls = m.querySelectorAll('.select__control');
        for (const ctrl of controls) {
            const label = getLabel(ctrl);
            ctrl.dispatchEvent(new MouseEvent('mousedown', {bubbles: true, cancelable: true}));
            ctrl.dispatchEvent(new MouseEvent('mouseup', {bubbles: true, cancelable: true}));
            ctrl.click();

            const options = Array.from(document.querySelectorAll('.select__option, [class*="-option"]'));
            if (options.length > 0) {
                let chosen = null;
                const lbl = label.toLowerCase();
                for (const opt of options) {
                    const ot = opt.innerText.trim().toLowerCase();
                    if (/clearance/i.test(lbl) && /no\\b|none\\b|never/i.test(ot)) { chosen = opt; break; }
                    if (/level/i.test(lbl) && /none\\b|n[/]a|not/i.test(ot)) { chosen = opt; break; }
                    if (/export/i.test(lbl) && /non.*us|other|foreign|none/i.test(ot)) { chosen = opt; break; }
                    if (/state|province/i.test(lbl) && /uttar pradesh|up\\b|other/i.test(ot)) { chosen = opt; break; }
                    if (/country/i.test(lbl) && /india/i.test(ot)) { chosen = opt; break; }
                    if (/pronoun/i.test(lbl) && /other|not.*listed|he|they/i.test(ot)) { chosen = opt; break; }
                    if (/location|currently in|where.*live|reside|based/i.test(lbl)) {
                        if (/india|uttar pradesh|noida/i.test(ot)) { chosen = opt; break; }
                        if (/remote|other|worldwide|anywhere/i.test(ot)) { chosen = opt; }
                    }
                }
                if (!chosen) {
                    if (/location|currently in|where.*live|reside|based/i.test(lbl)) {
                        const indiaOpt = options.find(o => /india|uttar pradesh|noida/i.test(o.innerText.toLowerCase()));
                        if (indiaOpt) chosen = indiaOpt;
                        else {
                            const remoteOpt = options.find(o => /remote|other|worldwide|anywhere/i.test(o.innerText.toLowerCase()));
                            if (remoteOpt) chosen = remoteOpt;
                        }
                    }
                }
                if (!chosen) chosen = options[0];
                chosen.dispatchEvent(new MouseEvent('mousedown', {bubbles: true, cancelable: true}));
                chosen.click();
                logs.push(`Selected dropdown option '${chosen.innerText.trim()}' for [${label.substring(0, 30)}]`);
            }
        }

        // 3. Native Select Dropdowns (Greenhouse / Lever custom questions)
        for (const sel of m.querySelectorAll('select:not([disabled])')) {
            if (sel.value && sel.selectedIndex > 0) continue;
            let chosenIndex = -1;
            for (let i = 1; i < sel.options.length; i++) {
                const optText = (sel.options[i].text || '').toLowerCase();
                const optVal = (sel.options[i].value || '').toLowerCase();
                if (/india|uttar pradesh|noida/i.test(optText + ' ' + optVal)) {
                    chosenIndex = i;
                    break;
                }
                if (/yes|authorized|remote|full time|bachelor|master|engineering|none|other/i.test(optText + ' ' + optVal)) {
                    chosenIndex = i;
                    break;
                }
            }
            if (chosenIndex === -1 && sel.options.length > 1) {
                chosenIndex = 1;
            }
            if (chosenIndex > 0) {
                sel.selectedIndex = chosenIndex;
                sel.dispatchEvent(new Event('change', { bubbles: true }));
                logs.push(`Selected option '${sel.options[chosenIndex].text.trim()}' for dropdown [${sel.name || 'select'}]`);
            }
        }

        // 3b. Unchecked Checkbox Groups with a 'None' / 'Not applicable' option
        const cbGroups = new Map();
        for (const cb of m.querySelectorAll('input[type="checkbox"]:not([disabled])')) {
            const grp = cb.closest('fieldset, [role="group"], div[class*="question"], div[class*="field"]') || cb.parentElement?.parentElement;
            if (!grp) continue;
            if (!cbGroups.has(grp)) cbGroups.set(grp, []);
            cbGroups.get(grp).push(cb);
        }
        for (const [grp, cbs] of cbGroups.entries()) {
            if (cbs.some(c => c.checked)) continue;
            for (const cb of cbs) {
                const lbl = (getLabel(cb) || cb.parentElement?.innerText || '').trim().toLowerCase();
                if (/^(none|none of the above|not applicable|n\\/a)$/i.test(lbl)) {
                    cb.click();
                    logs.push(`Checked '${lbl}' checkbox`);
                    break;
                }
            }
        }

        // 4. Text / Tel / URL / Number Inputs
        const textInputs = m.querySelectorAll('input[type="text"], input[type="tel"], input[type="url"], input[type="number"], input:not([type])');
        for (const inp of textInputs) {
            if (inp.disabled || inp.value.trim()) continue;
            if (inp.closest('.select__control')) continue;

            const label = getLabel(inp);
            const name = (inp.name || '').toLowerCase();
            const placeholder = (inp.placeholder || '').toLowerCase();
            const ctx = `${label} ${name} ${placeholder}`.toLowerCase();

            if (/first.*name|given.*name/i.test(ctx)) {
                const fname = c.first_name || (c.name ? c.name.split(' ')[0] : 'Abhishek');
                setVal(inp, fname);
                logs.push(`Filled first name: ${fname}`);
            } else if (/last.*name|family.*name|surname/i.test(ctx)) {
                const parts = (c.name || 'Abhishek Kumar').split(' ');
                const lname = c.last_name || (parts.length > 1 ? parts[parts.length - 1] : 'Kumar');
                setVal(inp, lname);
                logs.push(`Filled last name: ${lname}`);
            } else if (/full.*legal.*name|full.*name|^name$/i.test(ctx) || (ctx.includes('name') && !ctx.includes('company') && !ctx.includes('user') && !ctx.includes('skill') && !ctx.includes('college'))) {
                setVal(inp, c.name || 'Abhishek Kumar');
                logs.push(`Filled full name: ${c.name || 'Abhishek Kumar'}`);
            } else if (/email|e-mail|mail/i.test(ctx)) {
                setVal(inp, c.email || 'candidate@example.com');
                logs.push(`Filled email: ${c.email || 'candidate@example.com'}`);
            } else if (/phone|mobile|tel|contact/i.test(ctx)) {
                const digits = (c.mobile || '0000000000').replace(/\\D/g, '');
                const local10 = digits.length >= 10 ? digits.slice(-10) : digits;
                const e164 = local10 ? `+91${local10}` : (c.mobile || '').replace(/[\\s-]+/g, '');
                const wrap = inp.closest('[class*="field"], [class*="Field"], fieldset') || inp.parentElement?.parentElement || inp.parentElement;
                const wantsE164 = /\\+|country\\s*code|e\\.?164|international/i.test(ctx) && inp.type !== 'number' && inp.maxLength !== 10;
                let valToFill = wantsE164 ? e164 : local10;
                setVal(inp, valToFill);
                inp.dispatchEvent(new Event('blur', { bubbles: true }));
                const postWrapText = wrap ? (wrap.innerText || '').toLowerCase() : '';
                if (inp.getAttribute('aria-invalid') === 'true' || /invalid|valid phone|country code/i.test(postWrapText)) {
                    valToFill = valToFill === local10 ? e164 : local10;
                    setVal(inp, valToFill);
                    inp.dispatchEvent(new Event('blur', { bubbles: true }));
                }
                logs.push(`Filled phone: ${valToFill}`);
            } else if (/street|address/i.test(ctx)) {
                setVal(inp, c.street || 'Sector 62');
                logs.push(`Filled street address: ${c.street || 'Sector 62'}`);
            } else if (/city/i.test(ctx)) {
                setVal(inp, c.city || 'Noida');
                logs.push(`Filled city: ${c.city || 'Noida'}`);
            } else if (/state|province/i.test(ctx) && !ctx.includes('statement')) {
                setVal(inp, c.state || 'Uttar Pradesh');
                logs.push(`Filled state: ${c.state || 'Uttar Pradesh'}`);
            } else if (/country/i.test(ctx)) {
                setVal(inp, c.country || 'India');
                logs.push(`Filled country: ${c.country || 'India'}`);
            } else if (/zip|postal/i.test(ctx)) {
                setVal(inp, c.zip || '201309');
                logs.push(`Filled zip: ${c.zip || '201309'}`);
            } else if (/linkedin/i.test(ctx)) {
                setVal(inp, c.linkedin);
                logs.push(`Filled linkedin: ${c.linkedin}`);
            } else if (/github|git/i.test(ctx)) {
                setVal(inp, c.github);
                logs.push(`Filled github: ${c.github}`);
            } else if (/website|portfolio|link|url/i.test(ctx)) {
                setVal(inp, c.portfolio || c.linkedin || c.github);
                logs.push(`Filled portfolio: ${c.portfolio || c.linkedin}`);
            } else if (/current.*(ctc|salary|comp|package)|present.*(ctc|salary)/i.test(ctx)) {
                setVal(inp, inp.type === 'number' ? '519000' : (c.current_ctc || '5.19 LPA'));
                logs.push(`Filled current CTC: ${c.current_ctc || '5.19 LPA'}`);
            } else if (/expected.*(ctc|salary|comp|package)|desired.*(ctc|salary)|fixed.*(ctc|salary)/i.test(ctx)) {
                setVal(inp, inp.type === 'number' ? '850000' : (c.expected_ctc || '8.50 LPA'));
                logs.push(`Filled expected CTC: ${c.expected_ctc || '8.50 LPA'}`);
            } else if (/ctc|salary|compensation|expect/i.test(ctx)) {
                setVal(inp, inp.type === 'number' ? '850000' : (c.expected_ctc || '8.50 LPA'));
                logs.push(`Filled salary: ${c.expected_ctc || '8.50 LPA'}`);
            } else if (/notice|how.*soon|join|start.*date|availability/i.test(ctx)) {
                setVal(inp, inp.type === 'number' ? '30' : (c.notice_period || '30 days'));
                logs.push(`Filled notice period: ${c.notice_period || '30 days'}`);
            } else if (/relevant.*(exp|year)/i.test(ctx)) {
                setVal(inp, inp.type === 'number' ? '2' : (c.relevant_exp || '2 years'));
                logs.push(`Filled relevant experience: ${c.relevant_exp || '2 years'}`);
            } else if (/year.*(exp|experience)|total.*exp|how.*many.*year/i.test(ctx)) {
                setVal(inp, inp.type === 'number' ? '2.5' : (c.exp || '2.5 years'));
                logs.push(`Filled total experience: ${c.exp || '2.5 years'}`);
            } else if (/how.*are.*you.*using.*ai|ai.*in.*your.*current.*role/i.test(ctx)) {
                setVal(inp, c.ai_desc || 'Building end-to-end LLM applications, RAG pipelines with LangChain and FastAPI, and fine-tuning PyTorch models.');
                logs.push(`Filled AI experience for [${label.substring(0, 30)}]`);
            } else if (/qualification|degree|education|college|university|highest.*study|graduat/i.test(ctx)) {
                setVal(inp, c.highest_qualification || 'B.Tech in Electronics & Communication');
                logs.push(`Filled qualification: ${c.highest_qualification}`);
            } else if (/current.*location|where.*located|where.*live|currently.*live|residence|based in|living in/i.test(ctx)) {
                setVal(inp, c.current_location || 'Uttar Pradesh, India');
                logs.push(`Filled location: ${c.current_location || 'Uttar Pradesh, India'}`);
            } else if (/offer.*hand|any.*offer|competing.*offer|other.*offer/i.test(ctx)) {
                setVal(inp, c.offers_in_hand || '1');
                logs.push(`Filled offers in hand: ${c.offers_in_hand || '1'}`);
            } else if (/certif|course|training/i.test(ctx)) {
                setVal(inp, c.certifications || 'Certified in Machine Learning, Deep Learning, and Generative AI pipelines.');
                logs.push(`Filled certifications`);
            } else if (/why.*(join|us|company)|reason.*interest/i.test(ctx)) {
                setVal(inp, c.why_company || `Passionate about deploying scalable ML/AI models with hands-on expertise in ${c.role || 'AI/ML'}.`);
                logs.push(`Filled why company`);
            } else if (/project|achievement|describe|explain/i.test(ctx)) {
                setVal(inp, c.project_desc || 'Built end-to-end ML, RAG, and LLM applications using Python, PyTorch, Docker, and FastAPI.');
                logs.push(`Filled project description`);
            } else if (/skill|tech|tool|stack/i.test(ctx)) {
                setVal(inp, c.skills || 'Python, Machine Learning, Deep Learning, PyTorch, LLMs, FastAPI, MongoDB');
                logs.push(`Filled technical stack`);
            } else if (/ex-employee|ex.*employee|former.*employee|past.*employee|ex-any|worked.*before|previously.*employed/i.test(ctx)) {
                setVal(inp, 'No');
                logs.push(`Filled ex-employee: No`);
            } else if (/having.*pf|have.*pf|pf.*deduction|provident.*fund|\\bpf\\b|epf|uan/i.test(ctx)) {
                setVal(inp, 'Yes');
                logs.push(`Filled PF status: Yes`);
            } else {
                const fieldKey = (inp.name || inp.id || label || '').trim();
                if (c.ai_answers && fieldKey && c.ai_answers[fieldKey]) {
                    setVal(inp, c.ai_answers[fieldKey]);
                    logs.push(`Filled AI input '${c.ai_answers[fieldKey].substring(0, 30)}' for [${label.substring(0, 30) || name}]`);
                } else {
                    if (inp.type === 'number') setVal(inp, '2');
                    else setVal(inp, 'Yes');
                    logs.push(`Filled default '${inp.type === 'number' ? '2' : 'Yes'}' for [${label.substring(0, 30) || name}]`);
                }
            }
        }

        // Relocation vs Currently Living Custom Toggles (Wellfound tabs/buttons)
        const relocateToggles = Array.from(m.querySelectorAll('button, div[role="radio"], [class*="toggle"], [class*="tab"]'));
        for (const t of relocateToggles) {
            const txt = (t.innerText || '').trim().toLowerCase();
            if (/ready to relocate|willing to relocate|open to relocate|^relocate/i.test(txt)) {
                if (!t.classList.contains('active') && !t.getAttribute('aria-checked')) {
                    try {
                        t.click();
                        logs.push(`Clicked relocation toggle: '${t.innerText.trim().substring(0, 30)}'`);
                    } catch (e) {}
                }
            }
        }

        // 5. Radio Groups (screening questions)
        function getRadioOptLabel(r) {
            if (r.id) {
                try {
                    const escId = CSS.escape ? CSS.escape(r.id) : r.id;
                    const specific = m.querySelector(`label[for="${escId}"]`);
                    if (specific) return specific.innerText.trim().toLowerCase();
                } catch (e) {}
            }
            const p = r.parentElement;
            if (p) {
                const clone = p.cloneNode(true);
                for (const sub of clone.querySelectorAll('input')) sub.remove();
                const txt = clone.innerText.trim().toLowerCase();
                if (txt) return txt;
            }
            return (r.value || '').toLowerCase();
        }

        function getRadioQuestionText(group) {
            const r0 = group[0];
            const rg = r0.closest('[data-test*="RadioGroup"], fieldset, [role="radiogroup"]');
            const outer = (rg ? rg.parentElement : null)
                || r0.closest('label[for*="undefined"]')
                || r0.parentElement?.parentElement?.parentElement;
            return ((outer || r0.parentElement?.parentElement)?.innerText || '').toLowerCase();
        }

        const radioGroups = {};
        for (const r of m.querySelectorAll('input[type="radio"]')) {
            if (!radioGroups[r.name]) radioGroups[r.name] = [];
            radioGroups[r.name].push(r);
        }
        for (const rname in radioGroups) {
            const group = radioGroups[rname];
            if (group.some(r => r.checked)) continue;
            if (group[0].disabled) continue;

            // Full text of radio container has the real question
            const fullText = getRadioQuestionText(group);

            // Detect strict US/local-state residency lists (e.g. Jerry.ai) where India/Remote is absent
            if (/where do you.*reside|can only hire in the locations listed|if your location is not listed/i.test(fullText)) {
                const hasAllowed = group.some(r => /india|uttar pradesh|noida|remote|other|worldwide|international|outside/i.test(getRadioOptLabel(r)));
                if (!hasAllowed) {
                    logs.push(`__INELIGIBLE__:Residency restricted to specific non-India states/regions`);
                    return logs;
                }
            }

            let target = 'yes';
            if (/require.*sponsor|need.*sponsor|visa.*sponsor/i.test(fullText)) {
                target = 'no';
            } else if (/ex-employee|ex.*employee|former.*employee|past.*employee|ex-any|worked.*before|previously.*employed/i.test(fullText)) {
                target = 'no';
            } else if (/previously|applied.*before|interviewed.*before|interviewed.*in|applied.*in|cooling|cool.*off|last.*6.*month/i.test(fullText)) {
                target = 'no';
            } else if (/bond|service.*agreement/i.test(fullText)) {
                target = 'no';
            } else if (/based in.*(sf|bay area|san francisco|new york|nyc|boston|seattle|austin|us\\b|usa|united states|uk\\b|london|europe|canada)|located in.*(united states|us\\b|usa|uk\\b|canada|bay area|california|new york)/i.test(fullText)) {
                target = 'no';
            } else if (/having.*pf|have.*pf|pf.*deduction|provident.*fund|\\bpf\\b|epf|uan/i.test(fullText)) {
                target = 'yes';
            }

            let chosen = null;

            // PRIORITY: If group offers Relocation ("ready/willing to relocate") vs Currently in/live in
            const relocateRadio = group.find(r => {
                const optText = getRadioOptLabel(r) + ' ' + (r.value || '').toLowerCase();
                return /relocat|willing to move|ready to move|open to move/i.test(optText);
            });
            const currentlyInRadio = group.find(r => {
                const optText = getRadioOptLabel(r) + ' ' + (r.value || '').toLowerCase();
                return /currently in|currently live|live in|reside/i.test(optText);
            });

            if (relocateRadio && (currentlyInRadio || /relocat|currently in|live in/i.test(fullText))) {
                chosen = relocateRadio;
                target = 'relocate';
            } else {
                for (const r of group) {
                    const optLabel = getRadioOptLabel(r);
                    const val = (r.value || '').toLowerCase();
                    if (target === 'no' && (/^no\\b|\\bno\\b/.test(optLabel) || val === 'false' || val === '0')) {
                        chosen = r;
                        break;
                    }
                    if (target === 'yes' && (/^yes\\b|\\byes\\b/.test(optLabel) || val === 'true' || val === '1')) {
                        chosen = r;
                        break;
                    }
                }
            }
            if (!chosen) chosen = group[0];

            try {
                if (chosen.id) {
                    const escId = CSS.escape ? CSS.escape(chosen.id) : chosen.id;
                    const specificLbl = m.querySelector(`label[for="${escId}"]`);
                    if (specificLbl) specificLbl.click();
                }
                if (!chosen.checked) chosen.click();
            } catch (e) {}
            if (!chosen.checked) {
                const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'checked')?.set;
                if (setter) setter.call(chosen, true);
                else chosen.checked = true;
                chosen.dispatchEvent(new Event('click', { bubbles: true }));
                chosen.dispatchEvent(new Event('change', { bubbles: true }));
            }
            const chosenLabel = getRadioOptLabel(chosen) || chosen.value || target;
            logs.push(`Selected radio '${chosenLabel.substring(0, 30)}' (checked=${chosen.checked}) for [${fullText.split('\\n')[0].substring(0, 40)}...]`);
        }

        // 6. Checkboxes (Consent / Polygraph None)
        const checkedBoxes = new Set();
        for (const cb of m.querySelectorAll('input[type="checkbox"]:not(:disabled)')) {
            if (checkedBoxes.has(cb)) continue;
            const cbLabel = ((cb.closest('label') || cb.parentElement)?.innerText || '').toLowerCase();
            if (/^none\\b/i.test(cbLabel.trim())) {
                cb.click();
                cb.checked = true;
                cb.dispatchEvent(new Event('change', { bubbles: true }));
                checkedBoxes.add(cb);
                logs.push(`Checked checkbox [None]`);
                const parent = cb.closest('div') || m;
                for (const s of parent.querySelectorAll('input[type="checkbox"]')) checkedBoxes.add(s);
            } else if (!cb.checked && (/consent|agree|terms|confirm|certify|acknowledge/i.test(cbLabel) || !cbLabel)) {
                cb.click();
                cb.checked = true;
                cb.dispatchEvent(new Event('change', { bubbles: true }));
                checkedBoxes.add(cb);
                logs.push(`Checked checkbox [${cb.name || 'consent'}]`);
            }
        }

        return logs;
    }""", candidate)


def _extract_visible_post_age_days(page_text: str) -> tuple[int | None, str]:
    """Parse Wellfound job page text like 'Posted 7 months ago', '8 months ago', or '2 years ago'."""
    if not page_text:
        return None, ""
    head = page_text[:2500].lower()
    m = re.search(
        r"(?:\b(?:posted|reposted|updated)\s+|^\s*)(?:about\s+|over\s+|almost\s+)?"
        r"(\d+|a|an)\s+(day|week|month|year)s?\s+ago\b",
        head,
        flags=re.MULTILINE,
    )
    if not m:
        return None, ""
    qty_raw, unit = m.group(1), m.group(2)
    qty = 1 if qty_raw in ("a", "an") else int(qty_raw)
    mult = {"day": 1, "week": 7, "month": 30, "year": 365}[unit]
    return qty * mult, m.group(0)


def auto_apply_to_job(
    page: Page,
    job: dict,
    your_name: str,
    your_role: str,
    your_skills: str,
    your_exp: str,
    ollama_base: str,
    ollama_model: str,
    max_note_words: int = 80,
    your_mobile: str = "",
    your_linkedin: str = "",
    your_github: str = "",
    your_portfolio: str = "",
    current_ctc: str = "5.19 LPA",
    expected_ctc: str = "8.50 LPA",
    notice_period: str = "Immediately",
    highest_qualification: str = "B.Tech in Electronics & Communication",
    current_location: str = "Uttar Pradesh, India",
    offers_in_hand: str = "1",
    relevant_experience: str = "2 years",
    max_post_age_days: int = 30,
    your_email: str = "",
    your_alternate_email: str = "",
    your_alternate_mobile: str = "",
) -> dict:
    """
    Navigate to job page, click Apply, handle screening questions, fill intro note, submit.
    Uses JS click to bypass React modal overlay blocking.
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
        # Clean up any leftover overlay before navigation
        _close_any_blocking_modal(page)

        url = job.get("apply_url", "")
        if not url:
            result["message"] = "No apply URL"
            return result

        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
        except Exception:
            try:
                page.goto(url, timeout=20000)
            except Exception as nav_err:
                result["message"] = f"Navigation failed: {str(nav_err)[:100]}"
                return result

        # ── Progressive polling for Apply button or status (up to 12s for Next.js hydration) ──
        apply_btn = None
        for _ in range(12):
            # 0. Check for mid-run session expiry / login redirect
            if "/login" in (page.url or "").lower() or page.query_selector("input[id='user_email'], input[name='user[email]']"):
                result["status"]  = "session_expired"
                result["message"] = "Wellfound session expired or redirected to login"
                return result

            # 1. Check if job is closed / 404 / expired
            p_title = (page.title() or "").lower()
            closed_el = page.query_selector(
                "h1:has-text('Page not found'), "
                "h1:has-text('Job not found'), "
                "h2:has-text('Job not found'), "
                "[class*='404'], "
                "div:has-text('no longer accepting applications'), "
                "div:has-text('This job is closed'), "
                "span:has-text('Job Closed')"
            )
            if closed_el or "404" in p_title or "page not found" in p_title or "job not found" in p_title:
                result["status"]  = "closed"
                result["message"] = "Job has expired or is closed (404)"
                return result

            # 1b. Check visible posting age on page (skip 7-month / 3-year-old stale listings)
            if max_post_age_days > 0:
                try:
                    body_head = page.locator("body").inner_text(timeout=1500)
                except Exception:
                    body_head = ""
                age_days, age_label = _extract_visible_post_age_days(body_head)
                if age_days is not None and age_days > max_post_age_days:
                    print(f"[WF Apply] ⏳ Skipping stale posting: '{age_label}' (> {max_post_age_days}d)")
                    result["status"]  = "ineligible"
                    result["message"] = f"Stale posting ({age_label}) > {max_post_age_days}d"
                    return result

            # 2. Check if already applied or shows Undo (scoped to avoid navbar links)
            already = page.evaluate("""() => {
                // Check for Undo text or applied confirmation in main content
                const undo = Array.from(document.querySelectorAll('button, div, span')).find(el => {
                    if (el.closest('header, nav, [class*="styles_nav"]')) return false;
                    const txt = (el.innerText || '').trim();
                    return txt === 'Undo' || txt.startsWith('Undo ·') || txt.startsWith('You applied on') || txt.startsWith('Application submitted');
                });
                if (undo) return true;

                // Check for Applied button (e.g. '✓ Applied', 'Applied')
                const appliedBtn = Array.from(document.querySelectorAll('button')).find(el => {
                    if (el.closest('header, nav, [class*="styles_nav"]')) return false;
                    const txt = (el.innerText || '').trim().toLowerCase();
                    return txt === 'applied' || txt === '✓ applied' || txt.startsWith('applied ');
                });
                return !!appliedBtn;
            }""")
            if already:
                result["status"]  = "already_applied"
                result["message"] = "Already applied to this job"
                return result

            # 3. Check for active Apply button (must NOT be inside header or nav)
            candidates = page.query_selector_all(
                "main button:has-text('Apply'):not([disabled]), "
                "main a:has-text('Apply'):not([disabled]), "
                "button:has-text('Apply'):not([disabled]), "
                "button:has-text('Apply Now'):not([disabled]), "
                "button:has-text('Easy Apply'):not([disabled]), "
                "[data-test*='apply']:not([disabled]), "
                "[class*='applyButton']:not([disabled]), "
                "a[href*='/jobs/'][href*='/apply']:not([disabled])"
            )
            for c in candidates:
                try:
                    in_nav = c.evaluate("el => !!el.closest('header, nav, [class*=\"styles_nav\"]')")
                    if not in_nav and c.is_visible():
                        apply_btn = c
                        break
                except Exception:
                    pass

            if apply_btn:
                break
            time.sleep(1.0)

        if not apply_btn:
            result["status"]  = "closed"
            result["message"] = "Apply button not found on page (Job closed or expired)"
            return result

        # Check if external ATS link
        tag  = apply_btn.evaluate("el => el.tagName.toLowerCase()")
        href = apply_btn.get_attribute("href") or ""
        if tag == "a" and href and "wellfound.com" not in href:
            result["status"]      = "external_ats"
            result["is_external"] = True
            result["message"]     = f"External ATS: {href}"
            return result

        # ── Click Apply via JS (bypasses overlay) ─────────────────
        apply_btn.scroll_into_view_if_needed()
        time.sleep(0.5)
        _js_click_el(page, apply_btn)

        # ── Wait for modal content to render (innerText > 0) ──────
        modal = None
        for _ in range(12):
            time.sleep(0.5)
            modal = page.query_selector(".ReactModal__Content")
            if modal:
                text_len = modal.evaluate("e => (e.innerText || '').trim().length")
                if text_len > 10:
                    break

        if not modal:
            result["message"] = "Modal did not open"
            return result

        modal_text = modal.evaluate("e => e.innerText")

        # ── Check if External ATS managed outside Wellfound (e.g. Doximity) ──
        external_btn = modal.query_selector(
            "button:has-text('Apply on website'), "
            "a:has-text('Apply on website'), "
            "button:has-text('Apply on company website'), "
            "a:has-text('Apply on company website')"
        )
        if external_btn or "managed outside of wellfound" in modal_text.lower():
            ext_url = ""
            if external_btn and hasattr(external_btn, "get_attribute"):
                ext_url = external_btn.get_attribute("href") or ""
            print(f"[WF Apply] 🌐 External ATS detected in modal: {ext_url or 'Applications managed outside Wellfound'}")
            result["status"]      = "external_ats"
            result["is_external"] = True
            result["message"]     = f"External ATS: {ext_url or 'Applications managed outside Wellfound'}"
            _close_any_blocking_modal(page)
            return result

        # ── Check for Ineligibility / Location Restrictions ───────
        modal_lower = modal_text.lower()
        restriction_match = None
        for phrase in [
            "does not offer visa sponsorship",
            "requires all remote workers to be in-country",
            "not accepting applications from your current location",
            "your profile indicates you require sponsorship",
            "does not support the locations or timezones for remote work",
            "have you ever held a security clearance",
            "which level of security clearance",
            "types of polygraph",
            "type(s) of polygraph",
            "counterintelligence (ci) polygraph",
        ]:
            if phrase in modal_lower:
                restriction_match = phrase
                break

        # Detect sidebar lock: non-India country remote + Visa sponsorship Not Available + Relocation Not Allowed
        if not restriction_match:
            no_visa = "visa sponsorship\nnot available" in modal_lower
            no_reloc = "relocation\nnot allowed" in modal_lower
            m_rem = re.search(r"hires remotely in\n([^\n]+)", modal_lower)
            if no_visa and no_reloc and m_rem:
                rem_loc = m_rem.group(1).strip()
                if not any(ok in rem_loc for ok in ["everywhere", "worldwide", "anywhere", "india", "global", "apac", "asia"]):
                    restriction_match = f"Remote restricted to '{rem_loc}' with no visa sponsorship or relocation"

        if restriction_match:
            reason = restriction_match
            print(f"[WF Apply] 🚫 Ineligible: {reason}")
            result["status"]  = "ineligible"
            result["message"] = f"Ineligible: {reason}"
            _close_any_blocking_modal(page)
            return result

        # ── Prepare Candidate Information for Screening ───────────
        intro_note = _generate_intro_note(
            job, your_name, your_role, your_skills, your_exp,
            ollama_base, ollama_model, max_note_words
        )

        why_company_answer = _generate_ai_screening_answer(
            f"Why are you interested in joining {job.get('company', 'this company')} as {job.get('title', 'an engineer')}?",
            {"name": your_name, "role": your_role, "skills": your_skills, "exp": your_exp},
            job, ollama_base, ollama_model
        )

        candidate_data = {
            "name":                  your_name,
            "first_name":            your_name.split()[0] if your_name else "Abhishek",
            "last_name":             your_name.split()[-1] if len(your_name.split()) > 1 else "Kumar",
            "email":                 your_email or "",
            "alternate_email":       your_alternate_email or "",
            "mobile":                your_mobile or "",
            "phone":                 your_mobile or "",
            "alternate_mobile":      your_alternate_mobile or "",
            "alternate_phone":       your_alternate_mobile or "",
            "role":                  your_role,
            "skills":                your_skills,
            "exp":                   your_exp,
            "linkedin":              your_linkedin or "https://www.linkedin.com/in/your-profile/",
            "github":                your_github or "https://github.com/abhish12345",
            "portfolio":             your_portfolio or "https://your-portfolio.example.com/",
            "current_ctc":           current_ctc or "5.19 LPA",
            "expected_ctc":          expected_ctc or "8.50 LPA",
            "notice_period":         notice_period or "30 days",
            "highest_qualification": highest_qualification or "B.Tech in Electronics & Communication",
            "current_location":      current_location or "Uttar Pradesh, India",
            "state":                 "Uttar Pradesh",
            "country":               "India",
            "street":                "Sector 62",
            "city":                  "Noida",
            "zip":                   "201309",
            "offers_in_hand":        offers_in_hand or "1",
            "relevant_exp":          relevant_experience or "2 years",
            "salary":                expected_ctc or "8.50 LPA",
            "intro_note":            intro_note,
            "why_company":           why_company_answer,
            "ai_desc":               "Building end-to-end LLM applications, RAG pipelines with LangChain and FastAPI, and fine-tuning PyTorch models.",
            "certifications":        "Certified in Machine Learning, Deep Learning, and Generative AI pipelines.",
            "project_desc":          "Built end-to-end ML, RAG, and LLM applications using Python, PyTorch, Docker, and FastAPI.",
        }

        # ── Generate AI answers for any custom open-ended modal questions ──
        custom_qs = _extract_custom_modal_questions(modal)
        ai_answers: dict[str, str] = {}
        for q in custom_qs[:5]:
            ans = _generate_ai_screening_answer(
                q["question"], candidate_data, job, ollama_base, ollama_model
            )
            if ans:
                if q.get("is_number"):
                    m_num = re.search(r"\d+(?:\.\d+)?", ans)
                    ans = m_num.group(0) if m_num else "2"
                ai_answers[q["key"]] = ans
                log_qa_entry("wellfound", job, q["question"], ans, field_type="number" if q.get("is_number") else "custom_input", solver="ai_or_rule")
        candidate_data["ai_answers"] = ai_answers

        # ── Auto-fill screening questions & textareas ─────────────
        screening_logs = _handle_screening_questions(modal, candidate_data)
        for log in screening_logs:
            if log.startswith("__INELIGIBLE__:"):
                reason = log.split(":", 1)[1].strip()
                print(f"[WF Apply] 🚫 Ineligible: {reason}")
                result["status"]  = "ineligible"
                result["message"] = f"Ineligible: {reason}"
                _close_any_blocking_modal(page)
                return result
            print(f"[WF Apply] 📝 {log}")
            log_qa_entry("wellfound", job, log, log, field_type="dom_form", solver="dom")

        time.sleep(random.uniform(1.0, 1.8))

        # Re-query submit button
        submit_btn = modal.query_selector(
            "button[type='submit'], "
            "button:has-text('Send application'), "
            "button:has-text('Submit application'), "
            "button:has-text('Submit'), "
            "button:has-text('Send'), "
            "button:has-text('Apply'), "
            "[data-test*='submit']"
        )

        if not submit_btn:
            result["message"] = "Submit button not found in modal"
            _close_any_blocking_modal(page)
            return result

        # Check if submit button is still disabled
        if submit_btn.get_attribute("disabled") is not None:
            print(f"[WF Apply] ⚠️  Submit button remained disabled after filling form")
            # Log any inline validation errors if present
            errors = modal.evaluate("""m => {
                const errs = Array.from(m.querySelectorAll('[class*="error"], [class*="Error"], [aria-invalid="true"], [role="alert"], p[class*="text-red"], span[class*="text-red"]'));
                return errs.map(e => e.innerText.trim()).filter(Boolean).slice(0, 5);
            }""")
            if errors:
                print(f"[WF Apply] ⚠️ Form validation error(s): {', '.join(errors)}")
            result["status"]  = "ineligible"
            result["message"] = f"Ineligible or unfilled custom constraint: {', '.join(errors) if errors else 'submit disabled'}"
            _close_any_blocking_modal(page)
            return result

        # ── Click Submit ──────────────────────────────────────────
        submit_btn.scroll_into_view_if_needed()
        time.sleep(0.5)
        try:
            submit_btn.click(timeout=3000)
        except Exception:
            _js_click_el(page, submit_btn)

        # ── Accurate Success / Failure Verification Loop ─────────
        modal_success = None
        page_success = None
        modal_still_open = True

        for _ in range(8):
            time.sleep(0.8)
            modal_success = page.query_selector(
                ".ReactModal__Content :has-text('Application sent'), "
                ".ReactModal__Content :has-text('Your application was sent'), "
                ".ReactModal__Content :has-text('Application submitted'), "
                ".ReactModal__Content :has-text('Check your inbox'), "
                ".ReactModal__Content :has-text('View applications')"
            )
            page_success = page.query_selector(
                "button:has-text('Undo'), "
                "div:has-text('Undo ·'), "
                "button[disabled]:has-text('Applied'), "
                "div:has-text('You applied on')"
            )
            modal_still_open = page.query_selector(".ReactModal__Content, .ReactModal__Overlay--after-open") is not None
            if modal_success or page_success or not modal_still_open:
                break

        if modal_success or page_success or not modal_still_open:
            result["status"]  = "applied"
            result["message"] = "Successfully applied via Wellfound"
            _close_any_blocking_modal(page)
        else:
            # Check for validation errors inside modal
            errors = modal.evaluate("""m => {
                const errs = Array.from(m.querySelectorAll('[class*="error"], [class*="Error"], [aria-invalid="true"], [role="alert"], p[class*="text-red"], span[class*="text-red"], p[class*="text-rose"], span[class*="text-rose"]'));
                return errs.map(e => {
                    const txt = (e.innerText || '').trim();
                    if (txt) return txt;
                    const lbl = e.closest('label')?.innerText?.trim() || e.getAttribute('aria-label') || e.getAttribute('name') || e.getAttribute('placeholder') || '';
                    return lbl ? `Invalid: ${lbl.slice(0, 40)}` : '';
                }).filter(Boolean).slice(0, 5);
            }""")
            err_joined = ", ".join(errors) if errors else ""
            if errors:
                print(f"[WF Apply] ⚠️ Form validation error(s): {err_joined}")
            if any(p in err_joined.lower() for p in [
                "does not support the locations or timezones",
                "not accepting applications from your current location",
            ]):
                result["status"]  = "ineligible"
                result["message"] = f"Ineligible: {err_joined[:120]}"
            else:
                result["status"]  = "failed"
                result["message"] = f"Modal submission incomplete ({err_joined if err_joined else 'required screening question or error'})"
            _close_any_blocking_modal(page)

    except Exception as e:
        result["status"]  = "failed"
        result["message"] = str(e)[:200]
        _close_any_blocking_modal(page)
    finally:
        update_job_qa_status("wellfound", job.get("job_id", ""), result["status"])

    return result
