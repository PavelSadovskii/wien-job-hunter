"""SQLite database layer for Wien Job Hunter."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
DB_PATH = DATA_DIR / "jobs.db"

# Default exclusion rules tailored for Russian student on Austrian Aufenthaltsbewilligung Studierender (20h/week, AMS needed, German A2)
DEFAULT_EXCLUSIONS: list[dict[str, Any]] = [
    # Work permit / labor market access blockers
    {"phrase": "freier zugang zum österreichischen arbeitsmarkt", "category": "permit", "mode": "exclude", "note": "Требует свободного доступа без AMS"},
    {"phrase": "freien zugang zum österreichischen arbeitsmarkt", "category": "permit", "mode": "exclude", "note": "Требует свободного доступа без AMS"},
    {"phrase": "freier zugang zum arbeitsmarkt", "category": "permit", "mode": "exclude", "note": "Требует свободного доступа без AMS"},
    {"phrase": "freien zugang zum arbeitsmarkt", "category": "permit", "mode": "exclude", "note": "Требует свободного доступа без AMS"},
    {"phrase": "unbeschränkter zugang zum arbeitsmarkt", "category": "permit", "mode": "exclude", "note": "Без AMS-разрешения не подходит"},
    {"phrase": "gültige arbeitsbewilligung voraussetzung", "category": "permit", "mode": "exclude", "note": "Уже требуется готовое разрешение"},
    {"phrase": "gültige arbeitsbewilligung erforderlich", "category": "permit", "mode": "exclude", "note": "Уже требуется готовое разрешение"},
    {"phrase": "bestehende arbeitsbewilligung", "category": "permit", "mode": "exclude", "note": "Уже требуется готовое разрешение"},
    {"phrase": "arbeitsbewilligung für österreich erforderlich", "category": "permit", "mode": "exclude", "note": "Требуется готовое разрешение"},
    {"phrase": "arbeitserlaubnis für österreich erforderlich", "category": "permit", "mode": "exclude", "note": "Требуется готовое разрешение"},
    {"phrase": "eu-staatsbürgerschaft erforderlich", "category": "permit", "mode": "exclude", "note": "Только граждане ЕС"},
    {"phrase": "eu-bürgerschaft voraussetzung", "category": "permit", "mode": "exclude", "note": "Только граждане ЕС"},
    {"phrase": "österreichische staatsbürgerschaft", "category": "permit", "mode": "exclude", "note": "Требуется гражданство Австрии"},
    {"phrase": "unrestricted right to work in austria", "category": "permit", "mode": "exclude", "note": "Свободный доступ к рынку труда"},
    {"phrase": "valid work permit for austria required", "category": "permit", "mode": "exclude", "note": "Готовое разрешение на работу"},
    {"phrase": "free access to the austrian labor market", "category": "permit", "mode": "exclude", "note": "Свободный доступ к рынку труда"},
    {"phrase": "free access to the austrian labour market", "category": "permit", "mode": "exclude", "note": "Свободный доступ к рынку труда"},
    {"phrase": "свободный доступ к рынку труда", "category": "permit", "mode": "exclude", "note": "Русскоязычная формулировка"},
    {"phrase": "разрешение на работу в австрии", "category": "permit", "mode": "warn", "note": "Проверить, готов ли работодатель подать в AMS"},
    # High German requirements
    {"phrase": "deutsch b2", "category": "language", "mode": "exclude", "note": "Требуется немецкий B2"},
    {"phrase": "deutsch c1", "category": "language", "mode": "exclude", "note": "Требуется немецкий C1"},
    {"phrase": "deutsch c2", "category": "language", "mode": "exclude", "note": "Требуется немецкий C2"},
    {"phrase": "deutschkenntnisse b2", "category": "language", "mode": "exclude", "note": "Требуется немецкий B2"},
    {"phrase": "deutschkenntnisse c1", "category": "language", "mode": "exclude", "note": "Требуется немецкий C1"},
    {"phrase": "niveau b2", "category": "language", "mode": "exclude", "note": "Уровень B2"},
    {"phrase": "niveau c1", "category": "language", "mode": "exclude", "note": "Уровень C1"},
    {"phrase": "mindestens b2", "category": "language", "mode": "exclude", "note": "Минимум B2"},
    {"phrase": "mindestens c1", "category": "language", "mode": "exclude", "note": "Минимум C1"},
    {"phrase": "sehr gute deutschkenntnisse", "category": "language", "mode": "exclude", "note": "Очень хороший немецкий"},
    {"phrase": "ausgezeichnete deutschkenntnisse", "category": "language", "mode": "exclude", "note": "Отличный немецкий"},
    {"phrase": "hervorragende deutschkenntnisse", "category": "language", "mode": "exclude", "note": "Превосходный немецкий"},
    {"phrase": "perfekte deutschkenntnisse", "category": "language", "mode": "exclude", "note": "Идеальный немецкий"},
    {"phrase": "fließendes deutsch", "category": "language", "mode": "exclude", "note": "Свободный немецкий"},
    {"phrase": "fließend deutsch", "category": "language", "mode": "exclude", "note": "Свободный немецкий"},
    {"phrase": "verhandlungssicheres deutsch", "category": "language", "mode": "exclude", "note": "Деловой немецкий C1+"},
    {"phrase": "muttersprache deutsch", "category": "language", "mode": "exclude", "note": "Родной немецкий"},
    {"phrase": "deutsch auf muttersprachniveau", "category": "language", "mode": "exclude", "note": "Уровень носителя"},
    {"phrase": "fluent german", "category": "language", "mode": "exclude", "note": "Свободный немецкий"},
    {"phrase": "native german", "category": "language", "mode": "exclude", "note": "Родной немецкий"},
    {"phrase": "german b2", "category": "language", "mode": "exclude", "note": "Немецкий B2"},
    {"phrase": "german c1", "category": "language", "mode": "exclude", "note": "Немецкий C1"},
    {"phrase": "business fluent german", "category": "language", "mode": "exclude", "note": "Деловой немецкий"},
    {"phrase": "deutsch in wort und schrift", "category": "language", "mode": "exclude", "note": "Свободный устный и письменный немецкий"},
    {"phrase": "gute deutschkenntnisse", "category": "language", "mode": "warn", "note": "Обычно B1 — стоит проверить описание"},
    {"phrase": "deutsch b1", "category": "language", "mode": "warn", "note": "Уровень B1 — иногда берут с A2+"},
    # Unsuitable customer-facing retail / cashier roles (usually require high German)
    {"phrase": "verkäufer", "category": "role", "mode": "exclude", "note": "Продавец в магазин (нужен высокий немецкий)"},
    {"phrase": "verkaufsmitarbeiter", "category": "role", "mode": "exclude", "note": "Продавец в магазин"},
    {"phrase": "verkaufsberater", "category": "role", "mode": "exclude", "note": "Продавец-консультант"},
    {"phrase": "kassier", "category": "role", "mode": "exclude", "note": "Кассир (общение с клиентами на DE)"},
    {"phrase": "kassakraft", "category": "role", "mode": "exclude", "note": "Кассир"},
    {"phrase": "kassenkraft", "category": "role", "mode": "exclude", "note": "Кассир"},
    {"phrase": "einzelhandel", "category": "role", "mode": "exclude", "note": "Розничная торговля / магазин"},
    {"phrase": "feinkostmitarbeiter", "category": "role", "mode": "exclude", "note": "Продавец отдела Feinkost"},
    {"phrase": "filialmitarbeiter", "category": "role", "mode": "exclude", "note": "Сотрудник магазина / касса"},
    {"phrase": "shop assistant", "category": "role", "mode": "exclude", "note": "Продавец в магазин"},
    {"phrase": "sales assistant", "category": "role", "mode": "exclude", "note": "Продавец-консультант"},
    {"phrase": "retail sales", "category": "role", "mode": "exclude", "note": "Розничные продажи"},
    {"phrase": "kundenberatung", "category": "role", "mode": "exclude", "note": "Консультирование клиентов"},
    {"phrase": "продавец", "category": "role", "mode": "exclude", "note": "Продавец в магазин"},
    # Full-time only blockers (warn, because students can only work 20h/week legally)
    {"phrase": "nur vollzeit", "category": "hours", "mode": "exclude", "note": "Только полная занятость (>20ч/нед)"},
    {"phrase": "ausschließlich vollzeit", "category": "hours", "mode": "exclude", "note": "Только полная занятость"},
    {"phrase": "40 stunden/woche", "category": "hours", "mode": "warn", "note": "Указано 40ч/нед — студентам можно до 20ч"},
    {"phrase": "38,5 stunden", "category": "hours", "mode": "warn", "note": "Полная ставка 38.5ч — проверить возможность Teilzeit"},
]

DEFAULT_SETTINGS: dict[str, Any] = {
    "home_station": "U2 Lina-Loos-Platz (1220 Wien)",
    "home_lat": 48.2294,
    "home_lon": 16.4694,
    "max_commute_min": 60,
    "include_remote": True,
    "max_hours_week": 20,
    "gemini_api_key": "",
    "gemini_model": "gemini-3.5-flash-lite",
    "telegram_bot_token": "",
    "telegram_chat_id": "",
    "telegram_enabled": False,
    "adzuna_app_id": "",
    "adzuna_app_key": "",
    "jooble_api_key": "",
    "daily_scan_time": "07:30",
    "search_ai_enabled": True,
    "search_unskilled_enabled": True,
    "search_remote_enabled": True,
    "default_cv_language": "auto",
    "include_ams_note_default": True,
    "hide_excluded_by_default": True,
    "smtp_host": "smtp.gmail.com",
    "smtp_port": 465,
    "smtp_user": "",
    "smtp_password": "",
    "smtp_use_ssl": True,
}

DEFAULT_PROFILE: dict[str, Any] = {
    "completed": False,
    "full_name": "",
    "email": "",
    "phone": "",
    "address": "1220 Wien (nähe U2 Lina-Loos-Platz)",
    "birth_date": "",
    "nationality": "Russische Föderation",
    "residence_permit": "Aufenthaltsbewilligung Studierender (Österreich, bis 20 Std./Woche mit AMS-Beschäftigungsbewilligung ohne Arbeitsmarktprüfung)",
    "university": "Johannes Kepler Universität Linz (JKU)",
    "degree": "Bachelor Artificial Intelligence (3. Semester, Unterrichtssprache Englisch)",
    "expected_graduation": "2028",
    "languages": [
        {"name": "Russisch", "level": "Muttersprache"},
        {"name": "Englisch", "level": "Fließend (Studium auf Englisch)"},
        {"name": "Polnisch", "level": "B1"},
        {"name": "Deutsch", "level": "A2 (aktiv am Lernen)"},
    ],
    "ai_skills": "Python, Machine Learning Grundlagen, PyTorch / NumPy / Pandas, Datenanalyse, Git, SQL, Mathematik & Statistik",
    "general_skills": "Österreichischer Führerschein B, bereit für Nachtschicht / Spätschicht, zuverlässig, pünktlich, körperlich belastbar, schnelle Auffassungsgabe, Teamarbeit, flexibel bis 20 Std./Woche",
    "projects": "",
    "experience": "",
    "availability": "Sofort verfügbar, bis zu 20 Stunden/Woche (auch Nachtschicht, abends oder am Wochenende flexibel; österreichischer Führerschein B vorhanden)",
    "github_url": "",
    "linkedin_url": "",
    "photo_data_url": "",
    "notes": "",
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_conn(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def init_db(db_path: Path | None = None) -> None:
    conn = get_conn(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS profile (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                data TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS exclusions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                phrase TEXT NOT NULL UNIQUE,
                category TEXT NOT NULL DEFAULT 'custom',
                mode TEXT NOT NULL DEFAULT 'exclude',
                note TEXT NOT NULL DEFAULT '',
                enabled INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                external_id TEXT NOT NULL UNIQUE,
                source_id TEXT NOT NULL,
                source_name TEXT NOT NULL,
                title TEXT NOT NULL,
                company TEXT NOT NULL DEFAULT '',
                location TEXT NOT NULL DEFAULT '',
                district TEXT NOT NULL DEFAULT '',
                is_remote INTEGER NOT NULL DEFAULT 0,
                category TEXT NOT NULL DEFAULT 'unskilled',
                employment_type TEXT NOT NULL DEFAULT '',
                hours_per_week INTEGER,
                salary_text TEXT NOT NULL DEFAULT '',
                language_detected TEXT NOT NULL DEFAULT 'de',
                german_required TEXT NOT NULL DEFAULT '',
                commute_minutes INTEGER,
                commute_note TEXT NOT NULL DEFAULT '',
                commute_route_url TEXT NOT NULL DEFAULT '',
                url TEXT NOT NULL,
                apply_email TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL DEFAULT '',
                summary TEXT NOT NULL DEFAULT '',
                match_score INTEGER NOT NULL DEFAULT 50,
                is_excluded INTEGER NOT NULL DEFAULT 0,
                exclude_reasons TEXT NOT NULL DEFAULT '[]',
                warning_reasons TEXT NOT NULL DEFAULT '[]',
                positive_tags TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'new',
                notes TEXT NOT NULL DEFAULT '',
                published_at TEXT NOT NULL DEFAULT '',
                fetched_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_jobs_fetched ON jobs(fetched_at DESC);
            CREATE INDEX IF NOT EXISTS idx_jobs_category ON jobs(category);
            CREATE INDEX IF NOT EXISTS idx_jobs_excluded ON jobs(is_excluded);
            CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);

            CREATE TABLE IF NOT EXISTS applications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id INTEGER NOT NULL,
                language TEXT NOT NULL DEFAULT 'en',
                include_ams_note INTEGER NOT NULL DEFAULT 1,
                cv_json TEXT NOT NULL,
                cover_letter TEXT NOT NULL,
                tips TEXT NOT NULL DEFAULT '',
                generated_by TEXT NOT NULL DEFAULT 'template',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_apps_job ON applications(job_id);

            CREATE TABLE IF NOT EXISTS scan_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at TEXT NOT NULL,
                finished_at TEXT NOT NULL DEFAULT '',
                trigger_type TEXT NOT NULL DEFAULT 'manual',
                total_fetched INTEGER NOT NULL DEFAULT 0,
                new_jobs INTEGER NOT NULL DEFAULT 0,
                matched_jobs INTEGER NOT NULL DEFAULT 0,
                excluded_jobs INTEGER NOT NULL DEFAULT 0,
                source_stats TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'running'
            );

            CREATE TABLE IF NOT EXISTS sent_applications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id INTEGER NOT NULL,
                method TEXT NOT NULL DEFAULT 'email',
                recipient TEXT NOT NULL DEFAULT '',
                subject TEXT NOT NULL DEFAULT '',
                pdf_path TEXT NOT NULL DEFAULT '',
                sent_at TEXT NOT NULL,
                FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE CASCADE
            );
            """
        )

        # Safe column migration for existing DBs
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(jobs)").fetchall()}
        if "apply_email" not in cols:
            conn.execute("ALTER TABLE jobs ADD COLUMN apply_email TEXT NOT NULL DEFAULT ''")

        # Seed default settings if missing
        for k, v in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (k, json.dumps(v, ensure_ascii=False)),
            )

        # Seed default profile if missing
        cur = conn.execute("SELECT id FROM profile WHERE id = 1")
        if cur.fetchone() is None:
            conn.execute(
                "INSERT INTO profile (id, data, updated_at) VALUES (1, ?, ?)",
                (json.dumps(DEFAULT_PROFILE, ensure_ascii=False), now_iso()),
            )

        # Seed default exclusions only when table is completely empty
        cur = conn.execute("SELECT COUNT(*) AS cnt FROM exclusions")
        if cur.fetchone()["cnt"] == 0:
            ts = now_iso()
            for rule in DEFAULT_EXCLUSIONS:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO exclusions (phrase, category, mode, note, enabled, created_at)
                    VALUES (?, ?, ?, ?, 1, ?)
                    """,
                    (rule["phrase"].lower().strip(), rule["category"], rule["mode"], rule["note"], ts),
                )

        conn.commit()
    finally:
        conn.close()


def get_settings(db_path: Path | None = None) -> dict[str, Any]:
    conn = get_conn(db_path)
    try:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
        result = dict(DEFAULT_SETTINGS)
        for row in rows:
            try:
                result[row["key"]] = json.loads(row["value"])
            except Exception:
                result[row["key"]] = row["value"]
        return result
    finally:
        conn.close()


def update_settings(updates: dict[str, Any], db_path: Path | None = None) -> dict[str, Any]:
    conn = get_conn(db_path)
    try:
        for k, v in updates.items():
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (k, json.dumps(v, ensure_ascii=False)),
            )
        conn.commit()
    finally:
        conn.close()
    return get_settings(db_path)


def get_profile(db_path: Path | None = None) -> dict[str, Any]:
    conn = get_conn(db_path)
    try:
        row = conn.execute("SELECT data FROM profile WHERE id = 1").fetchone()
        if not row:
            return dict(DEFAULT_PROFILE)
        data = json.loads(row["data"])
        merged = dict(DEFAULT_PROFILE)
        merged.update(data)
        return merged
    finally:
        conn.close()


def save_profile(profile_data: dict[str, Any], db_path: Path | None = None) -> dict[str, Any]:
    current = get_profile(db_path)
    current.update(profile_data)
    conn = get_conn(db_path)
    try:
        conn.execute(
            "INSERT INTO profile (id, data, updated_at) VALUES (1, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
            (json.dumps(current, ensure_ascii=False), now_iso()),
        )
        conn.commit()
    finally:
        conn.close()
    return current


def list_exclusions(db_path: Path | None = None) -> list[dict[str, Any]]:
    conn = get_conn(db_path)
    try:
        rows = conn.execute(
            "SELECT id, phrase, category, mode, note, enabled, created_at FROM exclusions ORDER BY category, phrase"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def add_exclusion(
    phrase: str,
    category: str = "custom",
    mode: str = "exclude",
    note: str = "",
    db_path: Path | None = None,
) -> dict[str, Any]:
    clean = phrase.strip().lower()
    if not clean:
        raise ValueError("Фраза не может быть пустой")
    conn = get_conn(db_path)
    try:
        conn.execute(
            """
            INSERT INTO exclusions (phrase, category, mode, note, enabled, created_at)
            VALUES (?, ?, ?, ?, 1, ?)
            ON CONFLICT(phrase) DO UPDATE SET category=excluded.category, mode=excluded.mode, note=excluded.note, enabled=1
            """,
            (clean, category, mode, note, now_iso()),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM exclusions WHERE phrase = ?", (clean,)).fetchone()
        return dict(row)
    finally:
        conn.close()


def update_exclusion(rule_id: int, updates: dict[str, Any], db_path: Path | None = None) -> dict[str, Any] | None:
    allowed = {"phrase", "category", "mode", "note", "enabled"}
    fields = {k: v for k, v in updates.items() if k in allowed}
    if "phrase" in fields:
        fields["phrase"] = str(fields["phrase"]).strip().lower()
    if not fields:
        return None
    sets = ", ".join(f"{k} = ?" for k in fields)
    vals = list(fields.values()) + [rule_id]
    conn = get_conn(db_path)
    try:
        conn.execute(f"UPDATE exclusions SET {sets} WHERE id = ?", vals)
        conn.commit()
        row = conn.execute("SELECT * FROM exclusions WHERE id = ?", (rule_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def delete_exclusion(rule_id: int, db_path: Path | None = None) -> bool:
    conn = get_conn(db_path)
    try:
        cur = conn.execute("DELETE FROM exclusions WHERE id = ?", (rule_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def _hydrate_job(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    for col in ("exclude_reasons", "warning_reasons", "positive_tags"):
        try:
            d[col] = json.loads(d.get(col) or "[]")
        except Exception:
            d[col] = []
    d["is_remote"] = bool(d.get("is_remote"))
    d["is_excluded"] = bool(d.get("is_excluded"))
    return d


def upsert_job(job: dict[str, Any], db_path: Path | None = None) -> tuple[int, bool]:
    """Insert or update a job by external_id. Returns (job_id, is_new)."""
    ts = now_iso()
    conn = get_conn(db_path)
    try:
        existing = conn.execute(
            "SELECT id, status, notes FROM jobs WHERE external_id = ?",
            (job["external_id"],),
        ).fetchone()
        if existing:
            conn.execute(
                """
                UPDATE jobs SET
                    source_id=?, source_name=?, title=?, company=?, location=?, district=?,
                    is_remote=?, category=?, employment_type=?, hours_per_week=?, salary_text=?,
                    language_detected=?, german_required=?, commute_minutes=?, commute_note=?,
                    commute_route_url=?, url=?, apply_email=?, description=?, summary=?, match_score=?,
                    is_excluded=?, exclude_reasons=?, warning_reasons=?, positive_tags=?,
                    published_at=?, updated_at=?
                WHERE id=?
                """,
                (
                    job["source_id"],
                    job["source_name"],
                    job["title"],
                    job.get("company", ""),
                    job.get("location", ""),
                    job.get("district", ""),
                    1 if job.get("is_remote") else 0,
                    job.get("category", "unskilled"),
                    job.get("employment_type", ""),
                    job.get("hours_per_week"),
                    job.get("salary_text", ""),
                    job.get("language_detected", "de"),
                    job.get("german_required", ""),
                    job.get("commute_minutes"),
                    job.get("commute_note", ""),
                    job.get("commute_route_url", ""),
                    job["url"],
                    job.get("apply_email", ""),
                    job.get("description", ""),
                    job.get("summary", ""),
                    int(job.get("match_score", 50)),
                    1 if job.get("is_excluded") else 0,
                    json.dumps(job.get("exclude_reasons", []), ensure_ascii=False),
                    json.dumps(job.get("warning_reasons", []), ensure_ascii=False),
                    json.dumps(job.get("positive_tags", []), ensure_ascii=False),
                    job.get("published_at", ""),
                    ts,
                    existing["id"],
                ),
            )
            conn.commit()
            return int(existing["id"]), False

        cur = conn.execute(
            """
            INSERT INTO jobs (
                external_id, source_id, source_name, title, company, location, district,
                is_remote, category, employment_type, hours_per_week, salary_text,
                language_detected, german_required, commute_minutes, commute_note,
                commute_route_url, url, apply_email, description, summary, match_score,
                is_excluded, exclude_reasons, warning_reasons, positive_tags,
                status, notes, published_at, fetched_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'new', '', ?, ?, ?)
            """,
            (
                job["external_id"],
                job["source_id"],
                job["source_name"],
                job["title"],
                job.get("company", ""),
                job.get("location", ""),
                job.get("district", ""),
                1 if job.get("is_remote") else 0,
                job.get("category", "unskilled"),
                job.get("employment_type", ""),
                job.get("hours_per_week"),
                job.get("salary_text", ""),
                job.get("language_detected", "de"),
                job.get("german_required", ""),
                job.get("commute_minutes"),
                job.get("commute_note", ""),
                job.get("commute_route_url", ""),
                job["url"],
                job.get("apply_email", ""),
                job.get("description", ""),
                job.get("summary", ""),
                int(job.get("match_score", 50)),
                1 if job.get("is_excluded") else 0,
                json.dumps(job.get("exclude_reasons", []), ensure_ascii=False),
                json.dumps(job.get("warning_reasons", []), ensure_ascii=False),
                json.dumps(job.get("positive_tags", []), ensure_ascii=False),
                job.get("published_at", ""),
                ts,
                ts,
            ),
        )
        conn.commit()
        return int(cur.lastrowid), True
    finally:
        conn.close()


def query_jobs(filters: dict[str, Any] | None = None, db_path: Path | None = None) -> list[dict[str, Any]]:
    f = filters or {}
    where = ["1=1"]
    params: list[Any] = []

    if not f.get("show_excluded", False):
        where.append("is_excluded = 0")
    if f.get("only_excluded", False):
        where.append("is_excluded = 1")

    if f.get("category") and f["category"] != "all":
        where.append("category = ?")
        params.append(f["category"])

    if f.get("source_id") and f["source_id"] != "all":
        where.append("source_id = ?")
        params.append(f["source_id"])

    if f.get("status") and f["status"] != "all":
        where.append("status = ?")
        params.append(f["status"])
    elif not f.get("include_hidden", False):
        where.append("status != 'hidden'")

    if f.get("remote_mode") == "remote":
        where.append("is_remote = 1")
    elif f.get("remote_mode") == "vienna":
        where.append("is_remote = 0")

    if f.get("language") and f["language"] != "all":
        where.append("language_detected = ?")
        params.append(f["language"])

    max_commute = f.get("max_commute")
    if max_commute is not None and str(max_commute).isdigit():
        mc = int(max_commute)
        where.append("(is_remote = 1 OR commute_minutes IS NULL OR commute_minutes <= ?)")
        params.append(mc)

    if f.get("max_hours") is not None and str(f["max_hours"]).isdigit():
        mh = int(f["max_hours"])
        where.append("(hours_per_week IS NULL OR hours_per_week <= ?)")
        params.append(mh)

    q = (f.get("q") or "").strip()
    if q:
        like = f"%{q}%"
        where.append("(title LIKE ? OR company LIKE ? OR location LIKE ? OR description LIKE ?)")
        params.extend([like, like, like, like])

    if f.get("only_today"):
        today_prefix = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        where.append("fetched_at LIKE ?")
        params.append(f"{today_prefix}%")

    sort_map = {
        "score": "match_score DESC, fetched_at DESC",
        "newest": "fetched_at DESC, match_score DESC",
        "commute": "CASE WHEN is_remote = 1 THEN 0 ELSE COALESCE(commute_minutes, 999) END ASC, match_score DESC",
    }
    order_by = sort_map.get(f.get("sort", "score"), sort_map["score"])
    limit = min(int(f.get("limit", 200)), 500)

    sql = f"SELECT * FROM jobs WHERE {' AND '.join(where)} ORDER BY {order_by} LIMIT ?"
    params.append(limit)

    conn = get_conn(db_path)
    try:
        rows = conn.execute(sql, params).fetchall()
        jobs = [_hydrate_job(r) for r in rows]
        # Attach flag whether application exists
        if jobs:
            ids = [j["id"] for j in jobs]
            placeholders = ",".join("?" for _ in ids)
            app_rows = conn.execute(
                f"SELECT DISTINCT job_id FROM applications WHERE job_id IN ({placeholders})",
                ids,
            ).fetchall()
            has_app = {r["job_id"] for r in app_rows}
            for j in jobs:
                j["has_application"] = j["id"] in has_app
        return jobs
    finally:
        conn.close()


def get_job(job_id: int, db_path: Path | None = None) -> dict[str, Any] | None:
    conn = get_conn(db_path)
    try:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            return None
        job = _hydrate_job(row)
        apps = conn.execute(
            "SELECT * FROM applications WHERE job_id = ? ORDER BY updated_at DESC",
            (job_id,),
        ).fetchall()
        job["applications"] = []
        for a in apps:
            ad = dict(a)
            try:
                ad["cv_json"] = json.loads(ad["cv_json"])
            except Exception:
                ad["cv_json"] = {}
            ad["include_ams_note"] = bool(ad["include_ams_note"])
            job["applications"].append(ad)
        sent = conn.execute(
            "SELECT * FROM sent_applications WHERE job_id = ? ORDER BY sent_at DESC",
            (job_id,),
        ).fetchall()
        job["sent_history"] = [dict(s) for s in sent]
        return job
    finally:
        conn.close()


def record_sent_application(
    job_id: int,
    method: str,
    recipient: str,
    subject: str,
    pdf_path: str,
    db_path: Path | None = None,
) -> None:
    ts = now_iso()
    conn = get_conn(db_path)
    try:
        conn.execute(
            """
            INSERT INTO sent_applications (job_id, method, recipient, subject, pdf_path, sent_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (job_id, method, recipient, subject, pdf_path, ts),
        )
        row = conn.execute("SELECT notes FROM jobs WHERE id = ?", (job_id,)).fetchone()
        existing_notes = (row["notes"] if row else "") or ""
        stamp = ts[:16].replace("T", " ")
        entry = (
            f"[{stamp}] Отправлено на {recipient} ({subject})"
            if method == "email"
            else f"[{stamp}] Подготовлен отклик на сайте ({recipient})"
        )
        new_notes = f"{existing_notes}\n{entry}".strip() if existing_notes else entry
        conn.execute(
            "UPDATE jobs SET status='applied', notes=?, updated_at=? WHERE id=?",
            (new_notes, ts, job_id),
        )
        conn.commit()
    finally:
        conn.close()


def update_job_status(job_id: int, status: str, notes: str | None = None, db_path: Path | None = None) -> dict[str, Any] | None:
    conn = get_conn(db_path)
    try:
        if notes is None:
            conn.execute("UPDATE jobs SET status=?, updated_at=? WHERE id=?", (status, now_iso(), job_id))
        else:
            conn.execute(
                "UPDATE jobs SET status=?, notes=?, updated_at=? WHERE id=?",
                (status, notes, now_iso(), job_id),
            )
        conn.commit()
    finally:
        conn.close()
    return get_job(job_id, db_path)


def save_application(
    job_id: int,
    language: str,
    include_ams_note: bool,
    cv_json: dict[str, Any],
    cover_letter: str,
    tips: str,
    generated_by: str,
    db_path: Path | None = None,
) -> dict[str, Any]:
    ts = now_iso()
    conn = get_conn(db_path)
    try:
        existing = conn.execute(
            "SELECT id FROM applications WHERE job_id = ? AND language = ?",
            (job_id, language),
        ).fetchone()
        if existing:
            conn.execute(
                """
                UPDATE applications SET
                    include_ams_note=?, cv_json=?, cover_letter=?, tips=?, generated_by=?, updated_at=?
                WHERE id=?
                """,
                (
                    1 if include_ams_note else 0,
                    json.dumps(cv_json, ensure_ascii=False),
                    cover_letter,
                    tips,
                    generated_by,
                    ts,
                    existing["id"],
                ),
            )
            app_id = existing["id"]
        else:
            cur = conn.execute(
                """
                INSERT INTO applications (job_id, language, include_ams_note, cv_json, cover_letter, tips, generated_by, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    language,
                    1 if include_ams_note else 0,
                    json.dumps(cv_json, ensure_ascii=False),
                    cover_letter,
                    tips,
                    generated_by,
                    ts,
                    ts,
                ),
            )
            app_id = cur.lastrowid
        conn.commit()
        row = conn.execute("SELECT * FROM applications WHERE id = ?", (app_id,)).fetchone()
        ad = dict(row)
        ad["cv_json"] = json.loads(ad["cv_json"])
        ad["include_ams_note"] = bool(ad["include_ams_note"])
        return ad
    finally:
        conn.close()


def create_scan_run(trigger_type: str = "manual", db_path: Path | None = None) -> int:
    conn = get_conn(db_path)
    try:
        cur = conn.execute(
            "INSERT INTO scan_runs (started_at, trigger_type, status) VALUES (?, ?, 'running')",
            (now_iso(), trigger_type),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def finish_scan_run(
    run_id: int,
    total_fetched: int,
    new_jobs: int,
    matched_jobs: int,
    excluded_jobs: int,
    source_stats: list[dict[str, Any]],
    status: str = "completed",
    db_path: Path | None = None,
) -> None:
    conn = get_conn(db_path)
    try:
        conn.execute(
            """
            UPDATE scan_runs SET
                finished_at=?, total_fetched=?, new_jobs=?, matched_jobs=?, excluded_jobs=?, source_stats=?, status=?
            WHERE id=?
            """,
            (
                now_iso(),
                total_fetched,
                new_jobs,
                matched_jobs,
                excluded_jobs,
                json.dumps(source_stats, ensure_ascii=False),
                status,
                run_id,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def get_dashboard_stats(db_path: Path | None = None) -> dict[str, Any]:
    conn = get_conn(db_path)
    try:
        total = conn.execute("SELECT COUNT(*) AS c FROM jobs WHERE status != 'hidden'").fetchone()["c"]
        matched = conn.execute("SELECT COUNT(*) AS c FROM jobs WHERE is_excluded = 0 AND status != 'hidden'").fetchone()["c"]
        excluded = conn.execute("SELECT COUNT(*) AS c FROM jobs WHERE is_excluded = 1 AND status != 'hidden'").fetchone()["c"]
        ai_count = conn.execute("SELECT COUNT(*) AS c FROM jobs WHERE is_excluded = 0 AND category = 'ai' AND status != 'hidden'").fetchone()["c"]
        unskilled_count = conn.execute("SELECT COUNT(*) AS c FROM jobs WHERE is_excluded = 0 AND category = 'unskilled' AND status != 'hidden'").fetchone()["c"]
        applied = conn.execute("SELECT COUNT(*) AS c FROM jobs WHERE status IN ('applied', 'interview')").fetchone()["c"]
        today_prefix = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        today_new = conn.execute(
            "SELECT COUNT(*) AS c FROM jobs WHERE is_excluded = 0 AND fetched_at LIKE ?",
            (f"{today_prefix}%",),
        ).fetchone()["c"]
        last_scan_row = conn.execute("SELECT * FROM scan_runs ORDER BY id DESC LIMIT 1").fetchone()
        last_scan = None
        if last_scan_row:
            last_scan = dict(last_scan_row)
            try:
                last_scan["source_stats"] = json.loads(last_scan["source_stats"] or "[]")
            except Exception:
                last_scan["source_stats"] = []
        return {
            "total": total,
            "matched": matched,
            "excluded": excluded,
            "ai_count": ai_count,
            "unskilled_count": unskilled_count,
            "applied": applied,
            "today_new": today_new,
            "last_scan": last_scan,
        }
    finally:
        conn.close()
