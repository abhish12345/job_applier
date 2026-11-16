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
import time
import random
import json
from pathlib import Path
import requests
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
            f"Email: {profile.get('email', 'abhishekkumarnwd71@gmail.com')} | Mobile: {profile.get('mobile', '+91-9431853882')}",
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
            f"Technical Skills: {profile.get('key_skills', 'Python, Machine Learning, Deep Learning, Generative AI, LLMs, RAG, PyTorch, LangChain, FastAPI, Docker, Databricks, SQL, MongoDB')}",
            f"Provident Fund (PF): Yes, having PF in current company with active UAN",
            f"Ex-Employee Status: No, not an ex-employee or former employee of the hiring company",
            f"Background Verification: Clean legal record, authorized to work in India",
            f"Documents: All relieving letters, payslips, and education documents ready",
        ]
        kb_text = "\n".join(kb_lines)

    _SCREENING_DATA_CACHE = (rules, kb_text, profile)
    return _SCREENING_DATA_CACHE


def _word_based_screening_answer(clean_q: str, candidate: dict, job: dict) -> str:
    """
    Deterministic word-based screening answer engine (used directly and as safe fallback).
    Evaluates screening_qa.json rules first, then core candidate rules and tech rules.
    """
    q_lower = clean_q.lower()
    rules, _, _ = _load_screening_knowledge_base()
    needs_number = any(w in q_lower for w in ["number", "digit", "in lpa", "in year", "in days"])

    # 1. Check keyword rules from screening_qa.json
    for rule in rules:
        keywords = rule.get("keywords", [])
        if any(k in q_lower for k in keywords):
            if needs_number and rule.get("numeric_answer"):
                return str(rule["numeric_answer"])
            return str(rule.get("answer", ""))

    # 2. Name & Contact Info
    if any(k in q_lower for k in ["first name", "given name"]):
        return candidate.get("first_name", candidate.get("name", "Abhishek Kumar").split()[0])
    if any(k in q_lower for k in ["last name", "family name", "surname"]):
        parts = candidate.get("name", "Abhishek Kumar").split()
        return candidate.get("last_name", parts[-1] if len(parts) > 1 else "Kumar")
    if any(k in q_lower for k in ["full name", "your name", "candidate name", "what is your name"]):
        return candidate.get("name", "Abhishek Kumar")
    if any(k in q_lower for k in ["email", "e-mail", "mail address"]):
        return candidate.get("email", "abhishekkumarnwd71@gmail.com")
    if any(k in q_lower for k in ["phone", "mobile", "contact number", "whatsapp number"]):
        mob = candidate.get("mobile", candidate.get("phone", "+91-9431853882"))
        if any(w in q_lower for w in ["digit", "10", "number"]):
            return re.sub(r"\D", "", mob)[-10:]
        return mob
    if any(k in q_lower for k in ["linkedin"]):
        return candidate.get("linkedin", "https://www.linkedin.com/in/abhishek-kumar-a26b3522a/")
    if any(k in q_lower for k in ["github"]):
        return candidate.get("github", "https://github.com/abhish12345")
    if any(k in q_lower for k in ["portfolio", "website", "personal link"]):
        return candidate.get("portfolio", "https://abhi-portfolio-green.vercel.app/")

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
    """Generate a short AI intro note for the Wellfound apply modal."""
    try:
        prompt = (
            f"You are {your_name}, a {your_role} with {your_exp} of experience.\n"
            f"Skills: {your_skills}\n\n"
            f"Write a SHORT (under {max_words} words), confident, professional intro note "
            f"for a job application to '{job.get('title', 'this role')}' at "
            f"'{job.get('company', 'this company')}'.\n"
            f"Job context:\n{job.get('description', '')[:500]}\n\n"
            "Note: 2-3 sentences only. No greetings, no sign-off. Just the pitch. "
            "Be direct and specific to their tech stack."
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
                if answer and len(answer) >= 1:
                    return answer
        except Exception:
            # Model offline, timeout, or network error -> seamlessly fall back to word-based engine
            pass

    # Step 2: Fallback to deterministic word-based handling
    return _word_based_screening_answer(clean_q, candidate, job)


def _handle_screening_questions(modal, candidate: dict) -> list[str]:
    """
    Auto-detect and fill screening questions inside Wellfound apply modal:
    - Textareas: pitch / intro note / 'why us' note
    - Text inputs: Phone, LinkedIn, GitHub, Portfolio, Salary, Experience, etc.
    - Radio buttons: Work auth (Yes), Visa sponsorship (No), Relocation (Yes), etc.
    - Checkboxes: Consent / terms / confirmation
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

        // 1. Textareas (intro note / cover letter / 'why this company')
        const textareas = m.querySelectorAll('textarea');
        for (const ta of textareas) {
            if (!ta.value.trim() && !ta.disabled) {
                const taCtx = `${ta.name || ''} ${ta.placeholder || ''} ${ta.id || ''}`.toLowerCase();
                if (/why|reason|interest/i.test(taCtx)) {
                    setVal(ta, c.why_company || `Passionate about deploying scalable ML/AI models with hands-on expertise in ${c.role || 'AI/ML'}.`);
                    logs.push(`Filled textarea [why us]`);
                } else if (/project|achievement|describe/i.test(taCtx)) {
                    setVal(ta, c.project_desc || 'Built end-to-end ML, RAG, and LLM applications using Python, PyTorch, Docker, and FastAPI.');
                    logs.push(`Filled textarea [project]`);
                } else {
                    setVal(ta, c.intro_note || `I am an ${c.role} with hands-on experience building ML pipelines and deploying scalable models. Excited to contribute to this team.`);
                    logs.push(`Filled textarea [${ta.name || 'note'}]`);
                }
            }
        }

        // 2. Text / Tel / URL Inputs
        const textInputs = m.querySelectorAll('input[type="text"], input[type="tel"], input[type="url"], input:not([type])');
        for (const inp of textInputs) {
            if (inp.disabled || inp.value.trim()) continue;

            // Gather context from label, placeholder, name
            let label = '';
            let p = inp.parentElement;
            for (let i = 0; i < 4 && p && p !== m; i++) {
                const lbl = p.querySelector('label, [class*="label"], [class*="title"], [class*="question"]');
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
                logs.push(`Filled first name: ${fname}`);
            } else if (/last.*name|family.*name|surname/i.test(ctx)) {
                const parts = (c.name || 'Abhishek Kumar').split(' ');
                const lname = c.last_name || (parts.length > 1 ? parts[parts.length - 1] : 'Kumar');
                setVal(inp, lname);
                logs.push(`Filled last name: ${lname}`);
            } else if (/full.*name|candidate.*name|^name$/i.test(ctx) || (ctx.includes('name') && !ctx.includes('company') && !ctx.includes('user') && !ctx.includes('skill') && !ctx.includes('college'))) {
                setVal(inp, c.name || 'Abhishek Kumar');
                logs.push(`Filled full name: ${c.name || 'Abhishek Kumar'}`);
            } else if (/email|e-mail|mail/i.test(ctx)) {
                setVal(inp, c.email || 'abhishekkumarnwd71@gmail.com');
                logs.push(`Filled email: ${c.email || 'abhishekkumarnwd71@gmail.com'}`);
            } else if (/phone|mobile|tel|contact/i.test(ctx)) {
                setVal(inp, c.mobile);
                logs.push(`Filled phone: ${c.mobile}`);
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
                setVal(inp, c.current_ctc || '5.19 LPA');
                logs.push(`Filled current CTC: ${c.current_ctc || '5.19 LPA'}`);
            } else if (/expected.*(ctc|salary|comp|package)|desired.*(ctc|salary)|fixed.*(ctc|salary)/i.test(ctx)) {
                setVal(inp, c.expected_ctc || '8.50 LPA');
                logs.push(`Filled expected CTC: ${c.expected_ctc || '8.50 LPA'}`);
            } else if (/ctc|salary|compensation/i.test(ctx)) {
                setVal(inp, c.expected_ctc || '8.50 LPA');
                logs.push(`Filled salary: ${c.expected_ctc || '8.50 LPA'}`);
            } else if (/notice|how.*soon|join|start.*date|availability/i.test(ctx)) {
                setVal(inp, c.notice_period || '30 days');
                logs.push(`Filled notice period: ${c.notice_period || '30 days'}`);
            } else if (/relevant.*(exp|year)/i.test(ctx)) {
                setVal(inp, c.relevant_exp || '2 years');
                logs.push(`Filled relevant experience: ${c.relevant_exp || '2 years'}`);
            } else if (/year|total.*exp|experience/i.test(ctx)) {
                setVal(inp, c.exp || '2.5 years');
                logs.push(`Filled total experience: ${c.exp || '2.5 years'}`);
            } else if (/qualification|degree|education|college|university|highest.*study|graduat/i.test(ctx)) {
                setVal(inp, c.highest_qualification || 'B.Tech in Electronics & Communication');
                logs.push(`Filled qualification: ${c.highest_qualification}`);
            } else if (/current.*location|city|where.*located|based in|residence/i.test(ctx)) {
                setVal(inp, c.current_location || 'Noida, UP');
                logs.push(`Filled location: ${c.current_location || 'Noida, UP'}`);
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
            } else if (/having.*pf|have.*pf|pf.*deduction|provident.*fund|\bpf\b|epf|uan/i.test(ctx)) {
                setVal(inp, 'Yes');
                logs.push(`Filled PF status: Yes`);
            } else {
                setVal(inp, 'Yes');
                logs.push(`Filled default 'Yes' for [${label || name}]`);
            }
        }

        // 3. Radio Groups (screening questions)
        const radioGroups = {};
        for (const r of m.querySelectorAll('input[type="radio"]')) {
            if (!radioGroups[r.name]) radioGroups[r.name] = [];
            radioGroups[r.name].push(r);
        }
        for (const rname in radioGroups) {
            const group = radioGroups[rname];
            if (group.some(r => r.checked)) continue;
            if (group[0].disabled) continue;

            // Find question text
            let qText = '';
            let p = group[0].parentElement;
            for (let i = 0; i < 4 && p && p !== m; i++) {
                const heading = p.querySelector('label, [class*="label"], [class*="title"], [class*="question"]');
                if (heading && !heading.querySelector('input[type="radio"]')) {
                    qText = heading.innerText.toLowerCase();
                    break;
                }
                p = p.parentElement;
            }

            // Decide choice:
            // "Do you require sponsorship?" / "ex-employee?" -> choose 'no'
            // "Are you authorized to work?" / "having PF?" / "willing to relocate?" -> choose 'yes'
            let target = 'yes';
            if (/require.*sponsor|need.*sponsor|visa.*sponsor/i.test(qText)) {
                target = 'no';
            } else if (/ex-employee|ex.*employee|former.*employee|past.*employee|ex-any|worked.*before|previously.*employed/i.test(qText)) {
                target = 'no';
            } else if (/previously|applied.*before|interviewed.*before|interviewed.*in|applied.*in|cooling|cool.*off|last.*6.*month/i.test(qText)) {
                target = 'no';
            } else if (/bond|service.*agreement/i.test(qText)) {
                target = 'no';
            } else if (/having.*pf|have.*pf|pf.*deduction|provident.*fund|\bpf\b|epf|uan/i.test(qText)) {
                target = 'yes';
            }

            let chosen = null;
            for (const r of group) {
                const lbl = (r.closest('label') || r.parentElement)?.innerText.toLowerCase() || '';
                if (lbl.includes(target)) {
                    chosen = r;
                    break;
                }
            }
            if (!chosen) chosen = group[0];

            try {
                const clickTarget = chosen.closest('label') || chosen;
                clickTarget.click();
            } catch (e) {}
            chosen.checked = true;
            chosen.dispatchEvent(new Event('change', { bubbles: true }));
            logs.push(`Selected radio '${target}' for [${qText.substring(0, 35)}...]`);
        }

        // 4. Checkboxes (consent, terms)
        for (const cb of m.querySelectorAll('input[type="checkbox"]:not(:checked):not(:disabled)')) {
            try {
                const clickTarget = cb.closest('label') || cb;
                clickTarget.click();
            } catch (e) {}
            cb.checked = true;
            cb.dispatchEvent(new Event('change', { bubbles: true }));
            logs.push(`Checked checkbox [${cb.name || 'consent'}]`);
        }

        // 5. Select Dropdowns (Greenhouse / Lever custom questions)
        for (const sel of m.querySelectorAll('select:not([disabled])')) {
            if (sel.value && sel.selectedIndex > 0) continue;
            let chosenIndex = -1;
            for (let i = 1; i < sel.options.length; i++) {
                const optText = (sel.options[i].text || '').toLowerCase();
                const optVal = (sel.options[i].value || '').toLowerCase();
                if (/yes|authorized|india|remote|full time|bachelor|master|engineering/i.test(optText + ' ' + optVal)) {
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

        return logs;
    }""", candidate)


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
    current_location: str = "Noida, UP",
    offers_in_hand: str = "1",
    relevant_experience: str = "2 years",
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

        page.goto(url, wait_until="load", timeout=35000)

        # Wait up to 6 seconds for Apply button or status to mount in React DOM
        try:
            page.wait_for_selector(
                "button:has-text('Apply'), "
                "a:has-text('Apply'), "
                "[data-test='apply-button'], "
                "button:has-text('Applied')",
                timeout=6000
            )
        except Exception:
            pass
        time.sleep(1)

        # ── Find Active Apply button first ────────────────────────
        apply_btn = page.query_selector(
            "button:has-text('Apply'):not([disabled]), "
            "button:has-text('Easy Apply'):not([disabled]), "
            "[data-test='apply-button']:not([disabled]), "
            "a:has-text('Apply'):not([disabled]), "
            "a[href*='/jobs/'][href*='/apply']:not([disabled])"
        )

        if not apply_btn:
            # Check if job is closed / expired
            closed_el = page.query_selector(
                "div:has-text('no longer accepting applications'), "
                "div:has-text('This job is closed'), "
                "span:has-text('Job Closed')"
            )
            if closed_el:
                result["status"]  = "closed"
                result["message"] = "Job is closed / no longer accepting applications"
                return result

            # If no active Apply button, check if it's already applied or shows Undo
            already = page.query_selector(
                "button:has-text('Undo'), "
                "div:has-text('Undo ·'), "
                "button[disabled]:has-text('Applied'), "
                "div:has-text('You applied on'), "
                "div:has-text('Application submitted')"
            )
            if already:
                result["status"]  = "already_applied"
                result["message"] = "Already applied to this job"
                return result

            result["message"] = "Apply button not found on page"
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

        # ── Check for Ineligibility / Location Restrictions ───────
        modal_text = modal.evaluate("e => e.innerText")
        restriction_match = None
        for phrase in [
            "does not offer visa sponsorship",
            "requires all remote workers to be in-country",
            "not accepting applications from your current location",
            "Your profile indicates you require sponsorship",
        ]:
            if phrase.lower() in modal_text.lower():
                restriction_match = phrase
                break

        submit_btn = modal.query_selector(
            "button[type='submit'], "
            "button:has-text('Send application'), "
            "button:has-text('Submit application'), "
            "button:has-text('Submit'), "
            "button:has-text('Send')"
        )

        # If restricted or submit button disabled from start
        if restriction_match or (submit_btn and submit_btn.get_attribute("disabled") is not None):
            reason = restriction_match or "Employer disabled application from candidate's location/profile"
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
            "email":                 "abhishekkumarnwd71@gmail.com",
            "mobile":                your_mobile,
            "phone":                 your_mobile,
            "role":                  your_role,
            "skills":                your_skills,
            "exp":                   your_exp,
            "linkedin":              your_linkedin,
            "github":                your_github,
            "portfolio":             your_portfolio,
            "current_ctc":           current_ctc or "5.19 LPA",
            "expected_ctc":          expected_ctc or "8.50 LPA",
            "notice_period":         notice_period or "30 days",
            "highest_qualification": highest_qualification or "B.Tech in Electronics & Communication",
            "current_location":      current_location or "Noida, UP",
            "offers_in_hand":        offers_in_hand or "1",
            "relevant_exp":          relevant_experience or "2 years",
            "salary":                expected_ctc or "8.50 LPA",
            "intro_note":            intro_note,
            "why_company":           why_company_answer,
            "certifications":        "Certified in Machine Learning, Deep Learning, and Generative AI pipelines.",
            "project_desc":          "Built end-to-end ML, RAG, and LLM applications using Python, PyTorch, Docker, and FastAPI.",
        }

        # ── Auto-fill screening questions & textareas ─────────────
        screening_logs = _handle_screening_questions(modal, candidate_data)
        for log in screening_logs:
            print(f"[WF Apply] 📝 {log}")

        time.sleep(random.uniform(1.0, 1.8))

        # Re-query submit button
        submit_btn = modal.query_selector(
            "button[type='submit'], "
            "button:has-text('Send application'), "
            "button:has-text('Submit application'), "
            "button:has-text('Submit'), "
            "button:has-text('Send')"
        )

        if not submit_btn:
            result["message"] = "Submit button not found in modal"
            _close_any_blocking_modal(page)
            return result

        # Check if submit button is still disabled
        if submit_btn.get_attribute("disabled") is not None:
            print(f"[WF Apply] ⚠️  Submit button remained disabled after filling form")
            result["status"]  = "ineligible"
            result["message"] = "Ineligible or unfilled custom constraint"
            _close_any_blocking_modal(page)
            return result

        # ── Click Submit ──────────────────────────────────────────
        _js_click_el(page, submit_btn)
        time.sleep(random.uniform(2.5, 3.5))

        # ── Accurate Success / Failure Verification ───────────────
        # 1. Success confirmation text inside modal
        modal_success = page.query_selector(
            ".ReactModal__Content :has-text('Application sent'), "
            ".ReactModal__Content :has-text('Your application was sent'), "
            ".ReactModal__Content :has-text('Application submitted')"
        )

        # 2. Main page Apply button switched to 'Applied' or shows 'Undo'
        page_success = page.query_selector(
            "button:has-text('Undo'), "
            "div:has-text('Undo ·'), "
            "button[disabled]:has-text('Applied'), "
            "div:has-text('You applied on')"
        )

        # 3. Modal closed completely (.ReactModal__Content is gone)
        modal_still_open = page.query_selector(".ReactModal__Content, .ReactModal__Overlay--after-open") is not None

        if modal_success or page_success or not modal_still_open:
            result["status"]  = "applied"
            result["message"] = "Successfully applied via Wellfound"
            _close_any_blocking_modal(page)
        else:
            result["status"]  = "failed"
            result["message"] = "Modal submission incomplete (required screening question or error)"
            _close_any_blocking_modal(page)

    except Exception as e:
        result["status"]  = "failed"
        result["message"] = str(e)[:200]
        _close_any_blocking_modal(page)

    return result
