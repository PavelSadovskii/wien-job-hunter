"""Job classification, negative phrase exclusion, metadata extraction, and suitability scoring."""

from __future__ import annotations

import re
from typing import Any

from backend.applier import extract_apply_email
from backend.commute import estimate_commute
from backend.db import get_conn, get_settings, list_exclusions, now_iso

AI_KEYWORDS = (
    "artificial intelligence", "machine learning", "deep learning", "data science", "data scientist",
    "data analyst", "ai ", " ai", "ml ", "llm", "nlp", "computer vision", "pytorch", "tensorflow",
    "python", "junior developer", "working student", "werkstudent", "software intern", "ai intern",
    "ml intern", "data intern", "praktikum it", "praktikum data", "praktikum software", "research intern",
    "prompt engineer", "ai trainer", "data annotation", "ki-", "künstliche intelligenz",
    "junior software", "backend", "frontend", "full stack", "qa tester", "it support", "it-support",
    "student assistant", "studienassistent", "research assistant",
)

UNSKILLED_KEYWORDS = (
    "abwäscher", "spüler", "küchenhilfe", "küchengehilfe", "reinigung", "reinigungskraft", "zimmermädchen",
    "housekeeping", "lager", "lagermitarbeiter", "kommissionierer", "verpacker", "bauhelfer", "hilfsarbeiter",
    "hilfskraft", "aushilfe", "regalbetreuer", "regalschlichter", "zusteller", "zustellfahrer", "auslieferungsfahrer",
    "lieferant", "kurier", "fahrer", "gastronomie", "produktion", "produktionsmitarbeiter", "montagehelfer",
    "umzugshelfer", "nachtschicht", "nachtdienst", "nachtarbeit", "dishwasher", "cleaner", "warehouse",
    "kitchen helper", "packer", "delivery", "driver", "helper", "stewarding", "abwasch", "wäscher",
    "mitarbeiter/in lager", "sortierer", "paketdienst",
)

# Phrases that explicitly negate a strict German or permit requirement
SAFE_LANGUAGE_OVERRIDES = (
    "keine deutschkenntnisse", "ohne deutschkenntnisse", "deutsch nicht erforderlich",
    "german not required", "no german required", "english only", "english-speaking",
    "working language is english", "arbeitssprache englisch", "deutsch a1", "deutsch a2",
    "grundkenntnisse deutsch", "basisdeutsch", "basic german",
)

POSITIVE_SIGNALS: list[tuple[str, str, int]] = [
    ("english", "English OK", 10),
    ("englisch", "English OK", 8),
    ("working language is english", "Рабочий язык EN", 16),
    ("arbeitssprache englisch", "Рабочий язык EN", 16),
    ("english speaking", "English team", 14),
    ("english-speaking", "English team", 14),
    ("no german required", "Немецкий не нужен", 18),
    ("keine deutschkenntnisse", "Немецкий не нужен", 18),
    ("ohne deutsch", "Без немецкого", 16),
    ("grundkenntnisse deutsch", "Достаточно базового DE", 12),
    ("deutsch a2", "Подходит DE A2", 16),
    ("deutsch a1", "Подходит DE A1", 16),
    ("basic german", "Базовый DE", 14),
    ("student", "Для студентов", 12),
    ("werkstudent", "Werkstudent", 14),
    ("working student", "Working Student", 15),
    ("praktikum", "Стажировка (Praktikum)", 12),
    ("internship", "Internship", 14),
    ("intern ", "Intern", 10),
    ("teilzeit", "Teilzeit", 10),
    ("part-time", "Part-time", 10),
    ("part time", "Part-time", 10),
    ("geringfügig", "Geringfügig (до ~550€)", 9),
    ("20 stunden", "20 ч/нед", 14),
    ("20 std", "20 ч/нед", 14),
    ("20h", "20 ч/нед", 14),
    ("15 stunden", "15 ч/нед", 12),
    ("10 stunden", "10 ч/нед", 10),
    ("quereinsteiger", "Без опыта (Quereinsteiger)", 10),
    ("keine vorkenntnisse", "Без опыта", 12),
    ("entry level", "Entry-level", 10),
    ("entry-level", "Entry-level", 10),
    ("junior", "Junior", 8),
    ("polnisch", "Плюс: польский язык!", 14),
    ("polish", "Плюс: польский язык!", 14),
    ("russisch", "Плюс: русский язык!", 14),
    ("russian", "Плюс: русский язык!", 14),
    ("visa sponsorship", "Поддержка визы/AMS", 12),
    ("work permit support", "Поддержка AMS", 12),
    ("führerschein b", "🚗 Есть права B!", 12),
    ("b-führerschein", "🚗 Есть права B!", 12),
    ("fs b", "🚗 Есть права B!", 10),
    ("driving license", "🚗 Есть права B!", 10),
    ("nachtschicht", "🌙 Ночная смена ОК!", 12),
    ("nachtdienst", "🌙 Ночная смена ОК!", 12),
    ("nachtarbeit", "🌙 Ночная смена ОК!", 12),
    ("night shift", "🌙 Ночная смена ОК!", 12),
]

ENGLISH_MARKERS = (
    " the ", " and ", " with ", " we are looking ", " requirements ", " responsibilities ",
    " apply ", " team ", " experience ", " skills ", " role ", " position ",
)
GERMAN_MARKERS = (
    " und ", " wir suchen ", " dein profil ", " deine aufgaben ", " anforderungen ",
    " bewerbung ", " stunden ", " wien ", " gehalt ", " brutto ", " teilzeit ", " vollzeit ",
    " mitarbeiter ", " arbeitgeber ", " dich ", " sie ",
)


def detect_language(title: str, description: str) -> str:
    sample = f" {title} {description[:1500]} ".lower()
    en_hits = sum(1 for m in ENGLISH_MARKERS if m in sample)
    de_hits = sum(1 for m in GERMAN_MARKERS if m in sample)
    if en_hits >= de_hits + 2:
        return "en"
    if de_hits > 0:
        return "de"
    return "en" if en_hits > 0 else "de"


def detect_category(title: str, description: str, hint: str = "") -> str:
    if hint in ("ai", "unskilled"):
        # Double-check title so obvious misclassifications are fixed
        t_low = f" {title.lower()} "
        if any(k in t_low for k in ("abwäscher", "reinigung", "küchenhilfe", "lager", "bauhelfer", "spüler", "housekeeping")):
            return "unskilled"
        if any(k in t_low for k in ("machine learning", "artificial intelligence", "data scien", "python", "ai ", "ml ", "llm", "pytorch")):
            return "ai"
        return hint

    title_low = f" {title.lower()} "
    full_low = f" {title.lower()} {description[:1200].lower()} "
    ai_score = sum(3 for k in AI_KEYWORDS if k in title_low) + sum(1 for k in AI_KEYWORDS if k in full_low)
    unskilled_score = sum(3 for k in UNSKILLED_KEYWORDS if k in title_low) + sum(1 for k in UNSKILLED_KEYWORDS if k in full_low)
    return "ai" if ai_score > unskilled_score and ai_score >= 2 else "unskilled"


def extract_hours(title: str, description: str, employment_type: str = "") -> int | None:
    text = f"{title} {employment_type} {description[:2000]}".lower()
    # Look for explicit range like "15-20 Stunden" or "15 bis 20 Std."
    m_range = re.search(r"\b(\d{1,2})\s*(?:-|–|bis|to)\s*(\d{1,2})\s*(?:stunden|std\.?|h\b|hours)", text)
    if m_range:
        lo, hi = int(m_range.group(1)), int(m_range.group(2))
        if 4 <= lo <= 45 and 4 <= hi <= 45:
            return lo  # Minimum possible hours (if 15-30h, student can do 15-20h)

    # Single explicit hours like "20 Stunden/Woche" or "20h/Woche" or "20 Std"
    m_single = re.search(r"\b(\d{1,2})(?:[.,]5)?\s*(?:stunden|std\.?|h\s*/\s*woche|hours\s*/\s*week|wochenstunden)\b", text)
    if m_single:
        val = int(m_single.group(1))
        if 4 <= val <= 45:
            return val

    if "geringfügig" in text:
        return 10
    if "teilzeit" in text or "part-time" in text or "part time" in text or "werkstudent" in text or "working student" in text:
        return 20
    if "vollzeit" in text and "teilzeit" not in text and "part-time" not in text:
        return 38
    return None


def extract_salary(description: str, existing_salary: str = "") -> str:
    if existing_salary and len(existing_salary.strip()) >= 3:
        return existing_salary.strip()[:80]
    text = description[:3000]
    patterns = [
        r"(?:€|EUR)\s*\d[\d.,\s]{1,12}(?:\s*(?:-|–|bis)\s*(?:€|EUR)?\s*\d[\d.,\s]{1,12})?(?:\s*(?:brutto|netto)?(?:\s*/\s*(?:Monat|Jahr|Stunde|Std\.?|month|year|hour))?)",
        r"\d[\d.,]{2,9}\s*(?:€|EUR)(?:\s*(?:brutto|netto))?(?:\s*(?:pro\s+Monat|pro\s+Stunde|/\s*(?:Monat|Jahr|Std\.?)))?",
        r"\$\s*\d[\d,]{2,7}(?:\s*-\s*\$?\s*\d[\d,]{2,7})?(?:\s*/\s*(?:yr|year|hr|hour|mo))?",
    ]
    for pat in patterns:
        m = re.search(pat, text, flags=re.IGNORECASE)
        if m:
            return re.sub(r"\s+", " ", m.group(0)).strip()[:80]
    return ""


def detect_german_level(text_low: str) -> str:
    if any(p in text_low for p in ("keine deutschkenntnisse", "ohne deutschkenntnisse", "no german required", "german not required")):
        return "Не требуется"
    if re.search(r"\b(c2|muttersprache deutsch|muttersprachniveau)\b", text_low):
        return "C2 / Носитель"
    if re.search(r"\b(c1|verhandlungssicheres deutsch)\b", text_low):
        return "C1"
    if re.search(r"\b(deutsch\s*b2|niveau\s*b2|mindestens\s*b2|german\s*b2|sehr gute deutschkenntnisse|fließend\w*\s+deutsch|fluent german)\b", text_low):
        return "B2+"
    if re.search(r"\b(deutsch\s*b1|niveau\s*b1|gute deutschkenntnisse)\b", text_low):
        return "B1"
    if re.search(r"\b(deutsch\s*a2|deutsch\s*a1|grundkenntnisse deutsch|basic german|basisdeutsch)\b", text_low):
        return "A1–A2"
    return "Не указан"


def make_summary(description: str, max_len: int = 240) -> str:
    clean = re.sub(r"\s+", " ", (description or "")).strip()
    if len(clean) <= max_len:
        return clean
    return clean[: max_len - 1].rsplit(" ", 1)[0] + "…"


def evaluate_job(
    raw: dict[str, Any],
    exclusions: list[dict[str, Any]],
    settings: dict[str, Any],
) -> dict[str, Any]:
    """Enrich a raw job dictionary with commute time, exclusions, warnings, category, and match score."""
    title = (raw.get("title") or "").strip()
    company = (raw.get("company") or "").strip()
    location = (raw.get("location") or "").strip()
    description = (raw.get("description") or "").strip()
    employment_type = (raw.get("employment_type") or "").strip()
    is_remote = bool(raw.get("is_remote", False))

    text_low = f"{title}\n{company}\n{location}\n{employment_type}\n{description}".lower()

    # Auto-detect remote if mentioned in title/location
    if not is_remote and re.search(r"\b(100%\s*remote|fully remote|worldwide|remote\s*\(europe\)|anywhere)\b", f"{title} {location}".lower()):
        is_remote = True

    lang = raw.get("language_detected") or detect_language(title, description)
    category = detect_category(title, description, hint=raw.get("category_hint", ""))
    hours = raw.get("hours_per_week") or extract_hours(title, description, employment_type)
    salary_text = extract_salary(description, raw.get("salary_text", ""))
    apply_email = (raw.get("apply_email") or "").strip() or extract_apply_email(description)
    german_req = detect_german_level(text_low)

    commute = estimate_commute(
        location=location,
        description=description,
        is_remote=is_remote,
        home_label=settings.get("home_station", "U2 Lina-Loos-Platz (1220 Wien)"),
        home_lat=float(settings.get("home_lat", 48.2294)),
        home_lon=float(settings.get("home_lon", 16.4694)),
    )

    exclude_reasons: list[str] = []
    warning_reasons: list[str] = []
    positive_tags: list[str] = []

    has_safe_lang_override = any(p in text_low for p in SAFE_LANGUAGE_OVERRIDES)

    # 1. Check user-defined & default exclusion phrases
    for rule in exclusions:
        if not rule.get("enabled", 1):
            continue
        phrase = (rule.get("phrase") or "").strip().lower()
        if not phrase:
            continue
        if phrase in text_low:
            # Avoid false positive if language phrase appears with negation (rare, e.g. "keine sehr gute deutschkenntnisse nötig")
            if rule.get("category") == "language" and has_safe_lang_override and "keine " + phrase in text_low:
                continue
            label = rule.get("note") or f"Совпадение: «{phrase}»"
            entry = f"{phrase} ({label})" if label and label.lower() != phrase else phrase
            if rule.get("mode") == "warn":
                if entry not in warning_reasons:
                    warning_reasons.append(entry)
            else:
                if entry not in exclude_reasons:
                    exclude_reasons.append(entry)

    # 2. Check commute limit for non-remote Vienna jobs
    max_commute = int(settings.get("max_commute_min", 60))
    c_mins = commute["commute_minutes"]
    if not is_remote and c_mins is not None and c_mins > max_commute:
        exclude_reasons.append(f"Доезд ~{c_mins} мин > лимита {max_commute} мин ({commute['district']})")

    # 3. Check hours > 20 warning (unless explicitly full-time-only)
    max_hours = int(settings.get("max_hours_week", 20))
    if hours is not None and hours > max_hours:
        # Don't hard-exclude automatically if Teilzeit might be negotiable, unless "nur vollzeit" matched
        warning_reasons.append(f"Указано ~{hours} ч/нед (студенту разрешено до {max_hours} ч/нед — уточнить Teilzeit)")

    # 4. Positive tags & scoring
    score = 52
    if category == "ai":
        score += 12
        positive_tags.append("Профиль: ИИ / IT")
    else:
        positive_tags.append("Подработка / без опыта")

    seen_tags = set(positive_tags)
    for kw, tag, bonus in POSITIVE_SIGNALS:
        if kw in text_low and tag not in seen_tags:
            positive_tags.append(tag)
            seen_tags.add(tag)
            score += bonus

    if is_remote:
        positive_tags.append("🌍 Remote")
        score += 8
    elif c_mins is not None:
        if c_mins <= 20:
            positive_tags.append(f"🚇 Очень близко (~{c_mins} мин)")
            score += 14
        elif c_mins <= 35:
            positive_tags.append(f"🚇 Удобно по U2 (~{c_mins} мин)")
            score += 8
        elif c_mins <= 50:
            score += 2
        else:
            score -= 6

    if lang == "en":
        score += 10
        if "Язык: EN" not in seen_tags:
            positive_tags.append("Язык: EN")

    if hours is not None and hours <= max_hours:
        score += 12
        if f"≤{max_hours} ч/нед" not in seen_tags:
            positive_tags.append(f"≤{max_hours} ч/нед")

    # Penalties for warnings & exclusions
    score -= len(warning_reasons) * 10
    if exclude_reasons:
        score = min(score, 15)

    # Extra penalty for clearly senior AI roles
    if category == "ai" and re.search(r"\b(senior|lead|principal|staff engineer|head of|director|5\+\s*years|7\+\s*years)\b", title.lower()):
        warning_reasons.append("Уровень Senior/Lead — может не подойти для 3-го семестра")
        score -= 22

    score = max(0, min(100, int(score)))

    return {
        "external_id": raw["external_id"],
        "source_id": raw["source_id"],
        "source_name": raw["source_name"],
        "title": title or "Без названия",
        "company": company or "Работодатель не указан",
        "location": location or ("Remote" if is_remote else "Wien"),
        "district": commute["district"],
        "is_remote": is_remote,
        "category": category,
        "employment_type": employment_type or (f"~{hours}h/Woche" if hours else ""),
        "hours_per_week": hours,
        "salary_text": salary_text,
        "language_detected": lang,
        "german_required": german_req,
        "commute_minutes": c_mins,
        "commute_note": commute["commute_note"],
        "commute_route_url": commute["commute_route_url"],
        "url": raw["url"],
        "apply_email": apply_email,
        "description": description,
        "summary": raw.get("summary") or make_summary(description),
        "match_score": score,
        "is_excluded": len(exclude_reasons) > 0,
        "exclude_reasons": exclude_reasons,
        "warning_reasons": warning_reasons,
        "positive_tags": positive_tags[:8],
        "published_at": raw.get("published_at", ""),
    }


def reevaluate_all_jobs(db_path=None) -> dict[str, int]:
    """Re-apply current exclusion rules and commute settings to all stored jobs."""
    import json

    settings = get_settings(db_path)
    exclusions = list_exclusions(db_path)
    conn = get_conn(db_path)
    updated = 0
    excluded_count = 0
    try:
        rows = conn.execute("SELECT * FROM jobs").fetchall()
        ts = now_iso()
        for row in rows:
            raw = dict(row)
            raw["category_hint"] = raw.get("category", "")
            ev = evaluate_job(raw, exclusions, settings)
            conn.execute(
                """
                UPDATE jobs SET
                    district=?, is_remote=?, category=?, hours_per_week=?, salary_text=?,
                    language_detected=?, german_required=?, commute_minutes=?, commute_note=?,
                    commute_route_url=?, apply_email=?, match_score=?, is_excluded=?, exclude_reasons=?,
                    warning_reasons=?, positive_tags=?, updated_at=?
                WHERE id=?
                """,
                (
                    ev["district"],
                    1 if ev["is_remote"] else 0,
                    ev["category"],
                    ev["hours_per_week"],
                    ev["salary_text"],
                    ev["language_detected"],
                    ev["german_required"],
                    ev["commute_minutes"],
                    ev["commute_note"],
                    ev["commute_route_url"],
                    ev["apply_email"],
                    ev["match_score"],
                    1 if ev["is_excluded"] else 0,
                    json.dumps(ev["exclude_reasons"], ensure_ascii=False),
                    json.dumps(ev["warning_reasons"], ensure_ascii=False),
                    json.dumps(ev["positive_tags"], ensure_ascii=False),
                    ts,
                    row["id"],
                ),
            )
            updated += 1
            if ev["is_excluded"]:
                excluded_count += 1
        conn.commit()
    finally:
        conn.close()
    return {"updated": updated, "excluded": excluded_count, "matched": updated - excluded_count}
