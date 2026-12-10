"""Telegram morning digest and macOS desktop notification helpers."""

from __future__ import annotations

import html
import json
import platform
import ssl
import subprocess
import urllib.error
import urllib.request
from typing import Any

from backend.db import get_settings, query_jobs

try:
    import certifi

    SSL_CONTEXT = ssl.create_default_context(cafile=certifi.where())
except Exception:
    SSL_CONTEXT = ssl.create_default_context()


def send_macos_notification(title: str, message: str) -> bool:
    if platform.system() != "Darwin":
        return False
    safe_title = title.replace('"', '\\"')
    safe_msg = message.replace('"', '\\"')
    script = f'display notification "{safe_msg}" with title "{safe_title}"'
    try:
        subprocess.run(["osascript", "-e", script], check=False, timeout=5)
        return True
    except Exception:
        return False


def send_telegram_message(bot_token: str, chat_id: str, text_html: str) -> dict[str, Any]:
    token = (bot_token or "").strip()
    cid = (chat_id or "").strip()
    if not token or not cid:
        return {"ok": False, "message": "Заполните Bot Token и Chat ID в настройках"}

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": cid,
        "text": text_html[:4000],
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15, context=SSL_CONTEXT) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            if data.get("ok"):
                return {"ok": True, "message": "Сообщение отправлено в Telegram!"}
            return {"ok": False, "message": str(data.get("description") or "Telegram вернул ошибку")}
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", errors="replace")[:200]
        except Exception:
            pass
        return {"ok": False, "message": f"Telegram HTTP {e.code}: {detail or e.reason}"}
    except Exception as e:
        return {"ok": False, "message": f"Ошибка отправки в Telegram: {e}"}


def format_morning_digest(scan_summary: dict[str, Any], top_jobs: list[dict[str, Any]]) -> str:
    new_cnt = scan_summary.get("new_jobs", 0)
    matched_cnt = scan_summary.get("matched_jobs", 0)
    excluded_cnt = scan_summary.get("excluded_jobs", 0)

    lines = [
        "<b>☀️ Wien Job Hunter — Утренняя сводка</b>",
        f"Новых вакансий: <b>{new_cnt}</b> | Подходящих: <b>{matched_cnt}</b> | Отсеяно фильтром: {excluded_cnt}",
        "",
    ]
    if not top_jobs:
        lines.append("Сегодня новых подходящих вакансий пока не найдено. Открой приложение для проверки всех карточек.")
    else:
        lines.append("<b>🔥 Лучшие подходящие вакансии:</b>")
        for idx, j in enumerate(top_jobs[:10], 1):
            cat_icon = "🤖" if j.get("category") == "ai" else "🧰"
            commute = "🌍 Remote" if j.get("is_remote") else (
                f"🚇 ~{j['commute_minutes']} мин" if j.get("commute_minutes") is not None else "📍 Вена"
            )
            title = html.escape(str(j.get("title") or ""))
            company = html.escape(str(j.get("company") or ""))
            url = html.escape(str(j.get("url") or ""))
            score = j.get("match_score", 0)
            lines.append(f"{idx}. {cat_icon} <a href=\"{url}\">{title}</a> — {company}")
            lines.append(f"    {commute} · Оценка: <b>{score}%</b> · {html.escape(str(j.get('source_name') or ''))}")

    lines.append("")
    lines.append("Открой локальное приложение <code>http://127.0.0.1:8765</code>, чтобы сгенерировать резюме и письмо.")
    return "\n".join(lines)


def notify_after_scan(scan_summary: dict[str, Any], db_path=None) -> dict[str, Any]:
    settings = get_settings(db_path)
    top_jobs = scan_summary.get("top_new_matches") or query_jobs({"limit": 10, "sort": "score"}, db_path=db_path)

    mac_ok = send_macos_notification(
        "Wien Job Hunter",
        f"Сбор завершён: {scan_summary.get('new_jobs', 0)} новых, {scan_summary.get('matched_jobs', 0)} подходящих вакансий.",
    )

    tg_res = {"ok": False, "message": "Telegram выключен"}
    if settings.get("telegram_enabled") and settings.get("telegram_bot_token") and settings.get("telegram_chat_id"):
        digest = format_morning_digest(scan_summary, top_jobs)
        tg_res = send_telegram_message(
            settings["telegram_bot_token"],
            settings["telegram_chat_id"],
            digest,
        )

    return {"macos": mac_ok, "telegram": tg_res}
