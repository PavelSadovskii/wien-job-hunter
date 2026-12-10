#!/usr/bin/env python3
"""Local HTTP API and static web server for Wien Job Hunter."""

from __future__ import annotations

import json
import mimetypes
import os
import subprocess
import sys
import threading
import traceback
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.ai_engine import generate_application_for_job, list_gemini_models, test_gemini_connection
from backend.applier import (
    default_email_subject,
    ensure_application_and_pdf,
    send_job_application_email,
    test_smtp_connection,
)
from backend.db import (
    add_exclusion,
    delete_exclusion,
    get_dashboard_stats,
    get_job,
    get_profile,
    get_settings,
    init_db,
    list_exclusions,
    query_jobs,
    record_sent_application,
    save_profile,
    update_exclusion,
    update_job_status,
    update_settings,
)
from backend.filters import reevaluate_all_jobs
from backend.github_import import fetch_github_portfolio
from backend.notifier import format_morning_digest, notify_after_scan, send_telegram_message
from backend.sources import TOP_30_CATALOG, import_job_from_text, import_job_from_url, run_full_scan

SCAN_LOCK = threading.Lock()
SCAN_STATE: dict[str, Any] = {
    "running": False,
    "last_result": None,
    "last_error": "",
}


def _background_scan(send_notifications: bool = False) -> None:
    try:
        summary = run_full_scan(trigger_type="manual")
        if send_notifications:
            notify_after_scan(summary)
        with SCAN_LOCK:
            SCAN_STATE["last_result"] = summary
            SCAN_STATE["last_error"] = ""
    except Exception as e:
        with SCAN_LOCK:
            SCAN_STATE["last_error"] = str(e)
    finally:
        with SCAN_LOCK:
            SCAN_STATE["running"] = False


def get_scheduler_status() -> dict[str, Any]:
    plist = Path.home() / "Library" / "LaunchAgents" / "com.wienjobhunter.daily.plist"
    return {
        "installed": plist.exists(),
        "plist_path": str(plist),
        "install_script": str(ROOT / "install_schedule.sh"),
    }


class JobHunterHandler(BaseHTTPRequestHandler):
    server_version = "WienJobHunter/1.0"

    def log_message(self, format: str, *args: Any) -> None:
        if os.environ.get("QUIET_SERVER") != "1":
            super().log_message(format, *args)

    def _send_json(self, data: Any, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(min(length, 10 * 1024 * 1024))
        return json.loads(raw.decode("utf-8"))

    def _serve_static(self, rel_path: str) -> None:
        clean = rel_path.lstrip("/") or "index.html"
        target = (STATIC_DIR / clean).resolve()
        if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
            target = STATIC_DIR / "index.html"
        ctype, _ = mimetypes.guess_type(str(target))
        data = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", f"{ctype or 'application/octet-stream'}; charset=utf-8" if (ctype or "").startswith("text/") or ctype == "application/javascript" else (ctype or "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        qs = {k: v[0] for k, v in parse_qs(parsed.query).items()}

        try:
            if not path.startswith("/api/"):
                self._serve_static(path)
                return

            if path == "/api/health":
                self._send_json({"ok": True})
                return

            if path == "/api/dashboard":
                with SCAN_LOCK:
                    scan_state = dict(SCAN_STATE)
                self._send_json(
                    {
                        "stats": get_dashboard_stats(),
                        "settings": get_settings(),
                        "profile": get_profile(),
                        "scan": scan_state,
                        "scheduler": get_scheduler_status(),
                    }
                )
                return

            if path == "/api/jobs":
                filters = {
                    "category": qs.get("category", "all"),
                    "source_id": qs.get("source_id", "all"),
                    "status": qs.get("status", "all"),
                    "remote_mode": qs.get("remote_mode", "all"),
                    "language": qs.get("language", "all"),
                    "max_commute": qs.get("max_commute"),
                    "max_hours": qs.get("max_hours"),
                    "q": qs.get("q", ""),
                    "sort": qs.get("sort", "score"),
                    "show_excluded": qs.get("show_excluded") == "1",
                    "only_excluded": qs.get("only_excluded") == "1",
                    "only_today": qs.get("only_today") == "1",
                    "include_hidden": qs.get("include_hidden") == "1",
                    "limit": int(qs.get("limit", "200")),
                }
                self._send_json({"jobs": query_jobs(filters)})
                return

            if path.startswith("/api/jobs/"):
                parts = path.strip("/").split("/")
                if len(parts) == 3 and parts[2].isdigit():
                    job = get_job(int(parts[2]))
                    if not job:
                        self._send_json({"error": "Вакансия не найдена"}, 404)
                        return
                    self._send_json({"job": job})
                    return
                if len(parts) == 4 and parts[2].isdigit() and parts[3] == "cv.pdf":
                    job_id = int(parts[2])
                    lang = qs.get("language", "auto")
                    inc_ams = qs.get("ams", "1") != "0"
                    job, app, pdf_path = ensure_application_and_pdf(job_id, language=lang, include_ams_note=inc_ams)
                    data = pdf_path.read_bytes()
                    dl_name = f"CV_{job_id}.pdf" if app["language"] == "en" else f"Lebenslauf_{job_id}.pdf"
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "application/pdf")
                    self.send_header("Content-Disposition", f'attachment; filename="{dl_name}"')
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return

            if path == "/api/exclusions":
                self._send_json({"exclusions": list_exclusions()})
                return

            if path == "/api/profile":
                self._send_json({"profile": get_profile()})
                return

            if path == "/api/settings":
                self._send_json({"settings": get_settings(), "scheduler": get_scheduler_status()})
                return

            if path == "/api/sources":
                stats = get_dashboard_stats()
                last_stats = (stats.get("last_scan") or {}).get("source_stats") or []
                self._send_json({"catalog": TOP_30_CATALOG, "last_stats": last_stats})
                return

            if path == "/api/scan/status":
                with SCAN_LOCK:
                    self._send_json({"scan": dict(SCAN_STATE), "stats": get_dashboard_stats()})
                return

            self._send_json({"error": "Not found"}, 404)
        except Exception as e:
            traceback.print_exc()
            self._send_json({"error": str(e)}, 500)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        try:
            body = self._read_json()

            if path == "/api/scan/start":
                with SCAN_LOCK:
                    if SCAN_STATE["running"]:
                        self._send_json({"started": False, "message": "Сбор уже выполняется"})
                        return
                    SCAN_STATE["running"] = True
                    SCAN_STATE["last_error"] = ""
                notify = bool(body.get("notify", False))
                t = threading.Thread(target=_background_scan, args=(notify,), daemon=True)
                t.start()
                self._send_json({"started": True, "message": "Сбор вакансий запущен"})
                return

            if path == "/api/jobs/import-url":
                url = str(body.get("url") or "").strip()
                job = import_job_from_url(url)
                self._send_json({"job": job})
                return

            if path == "/api/jobs/import-text":
                job = import_job_from_text(
                    title=str(body.get("title") or ""),
                    company=str(body.get("company") or ""),
                    location=str(body.get("location") or "Wien"),
                    description=str(body.get("description") or ""),
                    url=str(body.get("url") or ""),
                    is_remote=bool(body.get("is_remote", False)),
                )
                self._send_json({"job": job})
                return

            if path.startswith("/api/jobs/") and path.endswith("/status"):
                parts = path.strip("/").split("/")
                job_id = int(parts[2])
                status = str(body.get("status") or "new")
                notes = body.get("notes")
                job = update_job_status(job_id, status, notes=notes)
                if not job:
                    self._send_json({"error": "Вакансия не найдена"}, 404)
                    return
                self._send_json({"job": job})
                return

            if path.startswith("/api/jobs/") and path.endswith("/generate"):
                parts = path.strip("/").split("/")
                job_id = int(parts[2])
                job = get_job(job_id)
                if not job:
                    self._send_json({"error": "Вакансия не найдена"}, 404)
                    return
                lang = str(body.get("language") or "auto")
                include_ams = bool(body.get("include_ams_note", True))
                app = generate_application_for_job(job, language=lang, include_ams_note=include_ams)
                profile = get_profile()
                self._send_json(
                    {
                        "application": app,
                        "default_subject": default_email_subject(job, profile, app["language"]),
                    }
                )
                return

            if path.startswith("/api/jobs/") and path.endswith("/apply-email"):
                parts = path.strip("/").split("/")
                job_id = int(parts[2])
                res = send_job_application_email(
                    job_id=job_id,
                    to_email=str(body.get("to_email") or ""),
                    subject=str(body.get("subject") or ""),
                    cover_letter=str(body.get("cover_letter") or ""),
                    language=str(body.get("language") or "auto"),
                    include_ams_note=bool(body.get("include_ams_note", True)),
                )
                self._send_json(res)
                return

            if path.startswith("/api/jobs/") and path.endswith("/prepare-portal-apply"):
                parts = path.strip("/").split("/")
                job_id = int(parts[2])
                lang = str(body.get("language") or "auto")
                include_ams = bool(body.get("include_ams_note", True))
                job, app, pdf_path = ensure_application_and_pdf(job_id, language=lang, include_ams_note=include_ams)
                if body.get("mark_applied", True):
                    record_sent_application(
                        job_id=job_id,
                        method="portal",
                        recipient=job.get("source_name") or job.get("url") or "website",
                        subject=job.get("title") or "",
                        pdf_path=str(pdf_path),
                    )
                self._send_json(
                    {
                        "ok": True,
                        "pdf_url": f"/api/jobs/{job_id}/cv.pdf",
                        "pdf_path": str(pdf_path),
                        "apply_url": job.get("url") or "",
                        "cover_letter": app.get("cover_letter") or "",
                    }
                )
                return

            if path == "/api/test/smtp":
                self._send_json(test_smtp_connection(override_settings=body))
                return

            if path == "/api/exclusions":
                rule = add_exclusion(
                    phrase=str(body.get("phrase") or ""),
                    category=str(body.get("category") or "custom"),
                    mode=str(body.get("mode") or "exclude"),
                    note=str(body.get("note") or ""),
                )
                recalc = reevaluate_all_jobs()
                self._send_json({"rule": rule, "recalc": recalc})
                return

            if path == "/api/exclusions/reevaluate":
                recalc = reevaluate_all_jobs()
                self._send_json({"recalc": recalc})
                return

            if path == "/api/profile":
                profile = save_profile(body)
                self._send_json({"profile": profile})
                return

            if path == "/api/profile/import-github":
                username = str(body.get("github_username") or body.get("github_url") or "").strip()
                token = str(body.get("github_token") or "").strip()
                include_forks = bool(body.get("include_forks", False))
                result = fetch_github_portfolio(username, token=token, include_forks=include_forks)
                if body.get("save_to_profile", False):
                    cur = get_profile()
                    existing_skills = [s.strip() for s in (cur.get("ai_skills") or "").split(",") if s.strip()]
                    merged_skills = list(dict.fromkeys(existing_skills + result["skills"]))
                    save_profile(
                        {
                            "github_url": result["github_url"] or cur.get("github_url", ""),
                            "projects": result["projects_text"] or cur.get("projects", ""),
                            "ai_skills": ", ".join(merged_skills),
                        }
                    )
                self._send_json(result)
                return

            if path == "/api/settings":
                settings = update_settings(body)
                recalc = reevaluate_all_jobs()
                self._send_json({"settings": settings, "recalc": recalc, "scheduler": get_scheduler_status()})
                return

            if path == "/api/test/gemini":
                settings = get_settings()
                key = str(body.get("gemini_api_key") or settings.get("gemini_api_key") or "")
                model = str(body.get("gemini_model") or settings.get("gemini_model") or "gemini-3.5-flash-lite")
                self._send_json(test_gemini_connection(key, model))
                return

            if path == "/api/gemini/models":
                settings = get_settings()
                key = str(body.get("gemini_api_key") or settings.get("gemini_api_key") or "")
                self._send_json(list_gemini_models(key))
                return

            if path == "/api/test/telegram":
                settings = get_settings()
                token = str(body.get("telegram_bot_token") or settings.get("telegram_bot_token") or "")
                chat_id = str(body.get("telegram_chat_id") or settings.get("telegram_chat_id") or "")
                if body.get("send_digest"):
                    stats = get_dashboard_stats()
                    top = query_jobs({"limit": 8, "sort": "score"})
                    summary = {
                        "new_jobs": stats.get("today_new", 0),
                        "matched_jobs": stats.get("matched", 0),
                        "excluded_jobs": stats.get("excluded", 0),
                    }
                    msg = format_morning_digest(summary, top)
                else:
                    msg = "<b>✅ Wien Job Hunter подключён!</b>\nУтренняя сводка вакансий по Вене (от U2 Lina-Loos-Platz) и Remote AI будет приходить сюда."
                self._send_json(send_telegram_message(token, chat_id, msg))
                return

            if path == "/api/scheduler/install":
                time_str = str(body.get("daily_scan_time") or "07:30")
                parts = time_str.split(":")
                hour = int(parts[0]) if parts and parts[0].isdigit() else 7
                minute = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 30
                update_settings({"daily_scan_time": f"{hour:02d}:{minute:02d}"})
                script = ROOT / "install_schedule.sh"
                proc = subprocess.run(
                    ["/bin/bash", str(script), str(hour), str(minute)],
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
                self._send_json(
                    {
                        "ok": proc.returncode == 0,
                        "message": (proc.stdout or proc.stderr or "").strip(),
                        "scheduler": get_scheduler_status(),
                    }
                )
                return

            if path == "/api/scheduler/remove":
                script = ROOT / "install_schedule.sh"
                proc = subprocess.run(
                    ["/bin/bash", str(script), "--remove"],
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
                self._send_json(
                    {
                        "ok": proc.returncode == 0,
                        "message": (proc.stdout or proc.stderr or "").strip(),
                        "scheduler": get_scheduler_status(),
                    }
                )
                return

            self._send_json({"error": "Not found"}, 404)
        except ValueError as e:
            self._send_json({"error": str(e)}, 400)
        except Exception as e:
            traceback.print_exc()
            self._send_json({"error": str(e)}, 500)

    def do_PATCH(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            body = self._read_json()
            if path.startswith("/api/exclusions/"):
                rule_id = int(path.strip("/").split("/")[-1])
                rule = update_exclusion(rule_id, body)
                if not rule:
                    self._send_json({"error": "Правило не найдено"}, 404)
                    return
                recalc = reevaluate_all_jobs()
                self._send_json({"rule": rule, "recalc": recalc})
                return
            self._send_json({"error": "Not found"}, 404)
        except Exception as e:
            self._send_json({"error": str(e)}, 500)

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if path.startswith("/api/exclusions/"):
                rule_id = int(path.strip("/").split("/")[-1])
                ok = delete_exclusion(rule_id)
                recalc = reevaluate_all_jobs()
                self._send_json({"deleted": ok, "recalc": recalc})
                return
            self._send_json({"error": "Not found"}, 404)
        except Exception as e:
            self._send_json({"error": str(e)}, 500)


def main() -> None:
    init_db()
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8765"))
    url = f"http://{host}:{port}"
    server = ThreadingHTTPServer((host, port), JobHunterHandler)
    print(f"Wien Job Hunter запущен: {url}", flush=True)
    if os.environ.get("NO_BROWSER") != "1":
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nОстановка сервера...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
