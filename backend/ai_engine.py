"""Tailored CV & Cover Letter generator using Gemini API (with high-quality offline fallback)."""

from __future__ import annotations

import json
import re
import ssl
import urllib.error
import urllib.request
from typing import Any

from backend.db import get_profile, get_settings, save_application

try:
    import certifi

    SSL_CONTEXT = ssl.create_default_context(cafile=certifi.where())
except Exception:
    SSL_CONTEXT = ssl.create_default_context()

AMS_NOTE_DE_A2 = (
    "Hinweis zur Arbeitserlaubnis: Ich habe eine österreichische Aufenthaltsbewilligung als Student "
    "und darf bis zu 20 Stunden pro Woche arbeiten. Die Beschäftigungsbewilligung beim AMS ist für "
    "Studierende im vereinfachten Verfahren ohne Arbeitsmarktprüfung möglich. Ich helfe gerne bei allen Unterlagen."
)

AMS_NOTE_EN = (
    "Work Permit Note: I hold an Austrian Student Residence Permit (Aufenthaltsbewilligung Studierender) "
    "and am legally permitted to work up to 20 hours/week. For students up to 20 hours/week, the AMS "
    "Beschäftigungsbewilligung follows a simplified process without a labor market test (ohne Arbeitsmarktprüfung)."
)


def _call_gemini(api_key: str, model: str, prompt: str, timeout: int = 35) -> dict[str, Any]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.45,
            "responseMimeType": "application/json",
        },
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key.strip(),
        },
    )
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CONTEXT) as resp:
        body = json.loads(resp.read().decode("utf-8", errors="replace"))

    candidates = body.get("candidates") or []
    if not candidates:
        raise RuntimeError("Gemini вернул пустой ответ")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    text = "".join(str(p.get("text") or "") for p in parts).strip()
    # Strip markdown code fences if any
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    return json.loads(text)


def test_gemini_connection(api_key: str, model: str = "gemini-3.5-flash-lite") -> dict[str, Any]:
    if not api_key.strip():
        return {"ok": False, "message": "Введите Gemini API Key"}
    try:
        res = _call_gemini(
            api_key,
            model,
            'Return JSON: {"status": "ok", "model_reply": "Gemini готов к генерации резюме"}',
            timeout=15,
        )
        return {"ok": True, "message": res.get("model_reply") or "Подключение успешно!"}
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", errors="replace")[:250]
        except Exception:
            pass
        return {"ok": False, "message": f"Ошибка HTTP {e.code}: {detail or e.reason}"}
    except Exception as e:
        return {"ok": False, "message": f"Ошибка подключения: {e}"}


def list_gemini_models(api_key: str) -> dict[str, Any]:
    """Fetch live available generateContent models for the user's Gemini API key."""
    if not api_key.strip():
        return {"ok": False, "models": [], "message": "Сначала вставь Gemini API Key"}
    url = "https://generativelanguage.googleapis.com/v1beta/models"
    req = urllib.request.Request(
        url,
        headers={"x-goog-api-key": api_key.strip(), "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15, context=SSL_CONTEXT) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        models: list[str] = []
        for m in data.get("models") or []:
            methods = m.get("supportedGenerationMethods") or []
            name = str(m.get("name") or "").replace("models/", "")
            if "generateContent" in methods and "gemini" in name.lower():
                models.append(name)
        return {"ok": True, "models": models, "message": f"Загружено моделей: {len(models)}"}
    except Exception as e:
        return {"ok": False, "models": [], "message": f"Не удалось получить список моделей: {e}"}


def _resolve_language(requested: str, job: dict[str, Any]) -> str:
    if requested in ("en", "de_a2", "de_b1"):
        return requested
    # Auto: English for AI/remote/English jobs; Simple German A2 for local Vienna unskilled/German jobs
    if job.get("language_detected") == "en" or job.get("is_remote") or job.get("category") == "ai":
        return "en"
    return "de_a2"


def _build_template_application(
    job: dict[str, Any],
    profile: dict[str, Any],
    lang: str,
    include_ams_note: bool,
) -> dict[str, Any]:
    full_name = profile.get("full_name") or "Vorname Nachname"
    title = job.get("title") or "Mitarbeiter/in"
    company = job.get("company") or "Ihr Unternehmen"
    is_ai = job.get("category") == "ai"

    raw_skills = profile.get("ai_skills") if is_ai else profile.get("general_skills")
    skills_list = [s.strip() for s in re.split(r"[,;\n]+", raw_skills or "") if s.strip()]
    if not skills_list:
        skills_list = (
            ["Python", "Machine Learning", "PyTorch / NumPy", "Git & SQL", "Data Analysis"]
            if is_ai
            else ["Zuverlässig & pünktlich", "Teamfähig", "Körperlich belastbar", "Schnelle Auffassungsgabe", "Flexibel bis 20h/Woche"]
        )

    projects_lines = [ln.strip() for ln in (profile.get("projects") or "").splitlines() if ln.strip()]
    exp_lines = [ln.strip() for ln in (profile.get("experience") or "").splitlines() if ln.strip()]
    languages = profile.get("languages") or [
        {"name": "Russisch", "level": "Muttersprache"},
        {"name": "Englisch", "level": "Fließend"},
        {"name": "Polnisch", "level": "B1"},
        {"name": "Deutsch", "level": "A2"},
    ]

    if lang == "en":
        headline = (
            f"Artificial Intelligence Student (BSc, 3rd Sem.) — {title}"
            if is_ai
            else f"Reliable University Student (up to 20h/week) — {title}"
        )
        summary = (
            f"Motivated 3rd-semester Artificial Intelligence Bachelor student at Johannes Kepler University (JKU, English-taught) "
            f"based in Vienna (1220). Eager to contribute to {company} in the role of {title} (up to 20h/week)."
            if is_ai
            else f"Dependable, hardworking university student living in Vienna (1220, U2 Lina-Loos-Platz), available immediately "
            f"for up to 20 hours/week. Quick learner, physically resilient, fluent in English, Polish (B1), Russian (native), and basic German (A2)."
        )
        education = [
            {
                "period": f"2025 – {profile.get('expected_graduation') or '2028'} (expected)",
                "institution": profile.get("university") or "Johannes Kepler University Linz (JKU)",
                "details": profile.get("degree") or "BSc Artificial Intelligence (3rd Semester, English-taught)",
            }
        ]
        ams_line = f"\n\n{AMS_NOTE_EN}" if include_ams_note else ""
        cover_letter = (
            f"Dear {company} Recruiting Team,\n\n"
            f"I am writing to apply for the {title} position. I am currently a 3rd-semester Bachelor student in "
            f"Artificial Intelligence at Johannes Kepler University (studied fully in English) and live in Vienna (1220).\n\n"
            + (
                f"Through my coursework and hands-on projects, I have built solid foundations in {', '.join(skills_list[:5])}. "
                f"I am excited to bring my analytical mindset, quick learning ability, and strong motivation to your team."
                if is_ai
                else f"I am looking for a reliable part-time job (up to 20 hours/week) alongside my studies. "
                f"I am punctual, physically resilient, comfortable working in shifts or weekends, and ready to start immediately."
            )
            + ams_line
            + f"\n\nI would be happy to discuss how I can support {company} in a short interview.\n\n"
            f"Kind regards,\n{full_name}\n{profile.get('phone') or ''}\n{profile.get('email') or ''}"
        ).strip()
        tips = (
            "Отправляй отклик на английском. В резюме сделай акцент на учебных проектах по Python/ML и готовности работать 15–20 ч/нед."
            if is_ai
            else "Вакансия выглядит подходящей под английский язык. Подчеркни пунктуальность, готовность выйти сразу и проживание рядом с U2."
        )
    else:
        # Clean, honest, polite German A2 (or slightly smoother B1)
        headline = (
            f"Student Artificial Intelligence (3. Semester) — {title}"
            if is_ai
            else f"Zuverlässiger Student (Teilzeit bis 20 Std./Woche) — {title}"
        )
        summary = (
            f"Ich studiere Artificial Intelligence (Bachelor, 3. Semester auf Englisch) und wohne in 1220 Wien. "
            f"Ich suche eine passende Stelle als {title} bis zu 20 Stunden pro Woche. "
            f"Ich bin pünktlich, motiviert und lerne sehr schnell."
            if lang == "de_a2"
            else f"Engagierter Student im 3. Semester des Bachelorstudiums Artificial Intelligence (auf Englisch) mit Wohnsitz in 1220 Wien. "
            f"Ich suche eine Teilzeitstelle bis 20 Stunden pro Woche als {title} und bringe hohe Zuverlässigkeit, Lernbereitschaft und Flexibilität mit."
        )
        education = [
            {
                "period": f"2025 – voraussichtlich {profile.get('expected_graduation') or '2028'}",
                "institution": profile.get("university") or "Johannes Kepler Universität Linz (JKU)",
                "details": profile.get("degree") or "Bachelor Artificial Intelligence (3. Semester, auf Englisch)",
            }
        ]
        ams_line = f"\n\n{AMS_NOTE_DE_A2}" if include_ams_note else ""
        if lang == "de_a2":
            cover_letter = (
                f"Sehr geehrte Damen und Herren,\n\n"
                f"ich interessiere mich sehr für die Stelle als {title} bei {company}.\n\n"
                f"Ich bin Student im 3. Semester (Artificial Intelligence) und wohne in 1220 Wien (U2 Lina-Loos-Platz). "
                + (
                    f"Ich habe gute Grundlagen in {', '.join(skills_list[:5])} und spreche fließend Englisch. "
                    f"Mein Deutsch ist aktuell auf Niveau A2, aber ich lerne aktiv weiter."
                    if is_ai
                    else f"Ich suche eine Teilzeitstelle bis zu 20 Stunden pro Woche. Ich bin sehr zuverlässig, pünktlich, "
                    f"körperlich belastbar und arbeite gerne im Team. Ich kann auch abends oder am Wochenende arbeiten. "
                    f"Ich spreche fließend Englisch, Polnisch (B1), Russisch (Muttersprache) und Deutsch auf Niveau A2."
                )
                + ams_line
                + f"\n\nIch kann sofort anfangen und freue mich sehr über ein kurzes Gespräch oder einen Probetag.\n\n"
                f"Mit freundlichen Grüßen,\n{full_name}\n{profile.get('phone') or ''}\n{profile.get('email') or ''}"
            ).strip()
        else:
            cover_letter = (
                f"Sehr geehrte Damen und Herren,\n\n"
                f"mit großem Interesse habe ich Ihre Stellenausschreibung als {title} bei {company} gelesen und bewerbe mich hiermit für diese Position.\n\n"
                f"Derzeit absolviere ich das 3. Semester meines englischsprachigen Bachelorstudiums in Artificial Intelligence "
                f"und lebe in 1220 Wien. "
                + (
                    f"Zu meinen Stärken zählen {', '.join(skills_list[:5])} sowie eine strukturierte, lernbereite Arbeitsweise."
                    if is_ai
                    else f"Für eine Teilzeittätigkeit bis 20 Stunden pro Woche bringe ich hohe Zuverlässigkeit, Pünktlichkeit, "
                    f"körperliche Belastbarkeit und zeitliche Flexibilität (inklusive Schicht- oder Wochenendarbeit) mit."
                )
                + " Ich spreche fließend Englisch, Polnisch (B1), Russisch (Muttersprache) sowie Deutsch auf Niveau A2."
                + ams_line
                + f"\n\nÜber eine Einladung zu einem persönlichen Gespräch oder Probearbeitstag freue ich mich sehr.\n\n"
                f"Mit freundlichen Grüßen,\n{full_name}\n{profile.get('phone') or ''}\n{profile.get('email') or ''}"
            ).strip()
        tips = (
            "Письмо написано на честном и понятном немецком A2 — работодатель сразу видит реальный уровень и твою готовность выйти на пробный день (Probetag). "
            "Для неквалифицированных вакансий в Вене очень хорошо работает также короткий звонок или визит лично с распечатанным PDF-резюме."
        )

    cv_json = {
        "full_name": full_name,
        "headline": headline,
        "email": profile.get("email") or "",
        "phone": profile.get("phone") or "",
        "address": profile.get("address") or "1220 Wien",
        "birth_date": profile.get("birth_date") or "",
        "nationality": profile.get("nationality") or "Russische Föderation",
        "work_permit": (
            AMS_NOTE_EN if lang == "en" else "Aufenthaltsbewilligung Studierender (bis 20h/Woche, AMS ohne Arbeitsmarktprüfung)"
        )
        if include_ams_note
        else "",
        "summary": summary,
        "skills": skills_list,
        "education": education,
        "projects": projects_lines,
        "experience": exp_lines,
        "languages": languages,
        "availability": profile.get("availability") or "Bis zu 20 Std./Woche, flexibel",
        "github_url": profile.get("github_url") or "",
        "linkedin_url": profile.get("linkedin_url") or "",
        "photo_data_url": profile.get("photo_data_url") or "",
    }
    return {"cv": cv_json, "cover_letter": cover_letter, "tips": tips}


def generate_application_for_job(
    job: dict[str, Any],
    language: str = "auto",
    include_ams_note: bool = True,
    db_path=None,
) -> dict[str, Any]:
    """Generate a tailored CV + Cover Letter via Gemini API (or template fallback) and persist it."""
    settings = get_settings(db_path)
    profile = get_profile(db_path)
    lang = _resolve_language(language, job)

    api_key = (settings.get("gemini_api_key") or "").strip()
    model = (settings.get("gemini_model") or "gemini-3.5-flash-lite").strip()

    generated_by = "template"
    result: dict[str, Any] | None = None

    if api_key:
        lang_instruction = {
            "en": "Write BOTH the CV content and the Cover Letter in clear, natural, professional English.",
            "de_a2": (
                "Write BOTH the CV content and the Cover Letter in clean, polite, SIMPLE German at CEFR A2 level "
                "(short clear sentences, correct grammar, no overly complex C1/C2 bureaucratic idioms, honest that German is A2)."
            ),
            "de_b1": "Write BOTH the CV content and the Cover Letter in polite, standard German at CEFR B1 level.",
        }[lang]

        ams_instruction = (
            f"Include a brief, polite 2-sentence note in the cover letter and CV work_permit field explaining that as an Austrian university student "
            f"the candidate can legally work up to 20h/week and the AMS Beschäftigungsbewilligung is simplified without a labor market test "
            f"(ohne Arbeitsmarktprüfung)."
            if include_ams_note
            else "Do NOT mention AMS or work permit details unless directly asked in the job post."
        )

        # Avoid sending huge base64 photos to LLM
        profile_for_prompt = {k: v for k, v in profile.items() if k != "photo_data_url"}

        prompt = f"""You are an expert Austrian career coach helping a university student in Vienna apply for a job.

CANDIDATE PROFILE:
{json.dumps(profile_for_prompt, ensure_ascii=False, indent=2)}

TARGET JOB:
- Title: {job.get('title')}
- Company: {job.get('company')}
- Location: {job.get('location')} ({job.get('district')})
- Category: {job.get('category')}
- Employment type: {job.get('employment_type')}
- Description:
{(job.get('description') or '')[:3500]}

INSTRUCTIONS:
1. {lang_instruction}
2. {ams_instruction}
3. Tailor the CV summary, headline, and skills specifically to this job WITHOUT inventing fake experience or fake employers.
4. Keep the cover letter concise (150–230 words), practical, and human-sounding.
5. Write "tips" in Russian (2–4 short actionable sentences for applying to this exact job in Vienna).
6. Return ONLY valid JSON with this exact schema:
{{
  "cv": {{
    "headline": "string",
    "summary": "string (2-3 sentences)",
    "skills": ["skill1", "skill2", "... up to 8 skills relevant to this job"],
    "education": [{{"period": "string", "institution": "string", "details": "string"}}],
    "projects": ["short bullet 1", "short bullet 2"],
    "experience": ["short bullet 1", "short bullet 2"],
    "availability": "string",
    "work_permit": "string (empty if AMS note disabled)"
  }},
  "cover_letter": "string with newlines",
  "tips": "string in Russian"
}}
"""
        try:
            ai_data = _call_gemini(api_key, model, prompt, timeout=35)
            base = _build_template_application(job, profile, lang, include_ams_note)
            ai_cv = ai_data.get("cv") if isinstance(ai_data.get("cv"), dict) else {}
            merged_cv = dict(base["cv"])
            for k in ("headline", "summary", "skills", "education", "projects", "experience", "availability", "work_permit"):
                if ai_cv.get(k):
                    merged_cv[k] = ai_cv[k]
            result = {
                "cv": merged_cv,
                "cover_letter": str(ai_data.get("cover_letter") or base["cover_letter"]).strip(),
                "tips": str(ai_data.get("tips") or base["tips"]).strip(),
            }
            generated_by = f"gemini:{model}"
        except Exception as e:
            fallback = _build_template_application(job, profile, lang, include_ams_note)
            fallback["tips"] = f"(Gemini недоступен: {str(e)[:90]} — использован встроенный шаблон)\n\n" + fallback["tips"]
            result = fallback
            generated_by = "template_fallback"

    if result is None:
        result = _build_template_application(job, profile, lang, include_ams_note)

    saved = save_application(
        job_id=int(job["id"]),
        language=lang,
        include_ams_note=include_ams_note,
        cv_json=result["cv"],
        cover_letter=result["cover_letter"],
        tips=result["tips"],
        generated_by=generated_by,
        db_path=db_path,
    )
    return saved
