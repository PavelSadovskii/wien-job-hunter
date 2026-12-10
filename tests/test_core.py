"""Automated unit and integration tests for Wien Job Hunter."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.ai_engine import generate_application_for_job
from backend.applier import ensure_application_and_pdf, extract_apply_email
from backend.commute import estimate_commute
from backend.db import (
    add_exclusion,
    get_dashboard_stats,
    get_job,
    get_profile,
    get_settings,
    init_db,
    list_exclusions,
    query_jobs,
    save_profile,
    upsert_job,
)
from backend.filters import evaluate_job, reevaluate_all_jobs
from backend.github_import import extract_github_username, parse_github_repos
from backend.notifier import format_morning_digest
from backend.sources import TOP_30_CATALOG, extract_json_ld_jobs, import_job_from_text, parse_indeed_rss
import server as srv


class TestWienJobHunter(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "test_jobs.db"
        init_db(self.db_path)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_commute_from_u2_lina_loos_platz(self) -> None:
        c_local = estimate_commute("1220 Wien, Aspernstraße")
        self.assertLessEqual(c_local["commute_minutes"], 15)

        c_u2 = estimate_commute("1020 Wien, Praterstern")
        self.assertLessEqual(c_u2["commute_minutes"], 25)

        c_center = estimate_commute("1010 Wien, Schottentor")
        self.assertLessEqual(c_center["commute_minutes"], 35)

        c_far = estimate_commute("1230 Wien, Liesing")
        self.assertGreater(c_far["commute_minutes"], 60)

        c_linz = estimate_commute("4040 Linz")
        self.assertGreater(c_linz["commute_minutes"], 60)

        c_remote = estimate_commute("Europe", is_remote=True)
        self.assertEqual(c_remote["commute_minutes"], 0)

    def test_exclusions_permit_and_german_b2(self) -> None:
        settings = get_settings(self.db_path)
        exclusions = list_exclusions(self.db_path)

        # Should be excluded: freier Zugang zum österreichischen Arbeitsmarkt
        bad_permit = evaluate_job(
            {
                "external_id": "t1",
                "source_id": "karriere_at",
                "source_name": "karriere.at",
                "title": "Lagermitarbeiter Teilzeit",
                "company": "Logistik GmbH",
                "location": "1220 Wien",
                "url": "https://example.com/1",
                "description": "Wir suchen Teilzeit 20h. Voraussetzung: freier Zugang zum österreichischen Arbeitsmarkt.",
            },
            exclusions,
            settings,
        )
        self.assertTrue(bad_permit["is_excluded"])
        self.assertTrue(any("arbeitsmarkt" in r for r in bad_permit["exclude_reasons"]))

        # Should be excluded: Deutsch B2
        bad_lang = evaluate_job(
            {
                "external_id": "t2",
                "source_id": "hokify_at",
                "source_name": "hokify.at",
                "title": "Reinigungskraft Teilzeit 20 Stunden",
                "company": "Clean AG",
                "location": "1020 Wien",
                "url": "https://example.com/2",
                "description": "Wir bieten 20 Stunden/Woche in 1020 Wien. Anforderung: Deutsch B2 und Erfahrung.",
            },
            exclusions,
            settings,
        )
        self.assertTrue(bad_lang["is_excluded"])
        self.assertEqual(bad_lang["german_required"], "B2+")

        # Should be excluded: retail / salesperson (Verkäufer / Einzelhandel)
        bad_retail = evaluate_job(
            {
                "external_id": "t2b",
                "source_id": "karriere_at",
                "source_name": "karriere.at",
                "title": "Verkäufer/in im Einzelhandel (Teilzeit 20h)",
                "company": "Supermarkt Wien",
                "location": "1220 Wien",
                "url": "https://example.com/2b",
                "description": "Teilzeit 20 Stunden/Woche in 1220 Wien als Verkaufsmitarbeiter an der Kassa.",
            },
            exclusions,
            settings,
        )
        self.assertTrue(bad_retail["is_excluded"])
        self.assertTrue(any("verkäufer" in r or "einzelhandel" in r for r in bad_retail["exclude_reasons"]))

        # Should match strongly: English AI Working Student 20h in 1020 Wien
        good_ai = evaluate_job(
            {
                "external_id": "t3",
                "source_id": "devjobs_at",
                "source_name": "devjobs.at",
                "title": "Working Student Artificial Intelligence / Python (20h)",
                "company": "Vienna AI Labs",
                "location": "1020 Wien",
                "url": "https://example.com/3",
                "description": "Working language is English, no German required. 20 hours/week for Bachelor AI students. PyTorch, Python.",
            },
            exclusions,
            settings,
        )
        self.assertFalse(good_ai["is_excluded"])
        self.assertEqual(good_ai["category"], "ai")
        self.assertEqual(good_ai["hours_per_week"], 20)
        self.assertGreaterEqual(good_ai["match_score"], 85)

        # Should match: Dishwashing / kitchen helper in 1220 Wien with basic German
        good_unskilled = evaluate_job(
            {
                "external_id": "t4",
                "source_id": "hokify_at",
                "source_name": "hokify.at",
                "title": "Abwäscher / Küchenhilfe (Teilzeit 20h)",
                "company": "Restaurant Donau",
                "location": "1220 Wien",
                "url": "https://example.com/4",
                "description": "Suche zuverlässigen Abwäscher für 20 Stunden/Woche in 1220 Wien. Grundkenntnisse Deutsch A2 ausreichend, Quereinsteiger willkommen.",
            },
            exclusions,
            settings,
        )
        self.assertFalse(good_unskilled["is_excluded"])
        self.assertEqual(good_unskilled["category"], "unskilled")
        self.assertLessEqual(good_unskilled["commute_minutes"], 15)

    def test_custom_exclusion_reevaluation(self) -> None:
        job = import_job_from_text(
            title="Kurier Fahrer Teilzeit",
            company="Fast GmbH",
            location="1220 Wien",
            description="20 Stunden pro Woche. Führerschein B erforderlich.",
            db_path=self.db_path,
        )
        self.assertFalse(job["is_excluded"])

        add_exclusion("führerschein b", category="custom", mode="exclude", note="Нет прав", db_path=self.db_path)
        recalc = reevaluate_all_jobs(self.db_path)
        self.assertEqual(recalc["excluded"], 1)
        refreshed = get_job(job["id"], self.db_path)
        self.assertTrue(refreshed["is_excluded"])

    def test_json_ld_parser(self) -> None:
        sample_html = """
        <html><head><script type="application/ld+json">
        {
          "@context": "https://schema.org/",
          "@type": "JobPosting",
          "title": "Junior Machine Learning Intern",
          "description": "<p>20h/week in Vienna. English speaking team.</p>",
          "hiringOrganization": {"@type": "Organization", "name": "AI Austria GmbH"},
          "jobLocation": {"@type": "Place", "address": {"postalCode": "1010", "addressLocality": "Wien"}},
          "employmentType": "PART_TIME",
          "url": "/jobs/12345"
        }
        </script></head><body></body></html>
        """
        jobs = extract_json_ld_jobs(sample_html, "karriere_at", "karriere.at", "https://www.karriere.at")
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["title"], "Junior Machine Learning Intern")
        self.assertEqual(jobs[0]["company"], "AI Austria GmbH")
        self.assertIn("1010", jobs[0]["location"])

    def test_indeed_rss_parser(self) -> None:
        rss = """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel>
          <item>
            <title>Lagermitarbeiter Teilzeit (20h) - Donau Logistik - 1220 Wien</title>
            <link>https://at.indeed.com/viewjob?jk=abc123</link>
            <description>&lt;p&gt;20 Stunden pro Woche, keine Vorkenntnisse nötig.&lt;/p&gt;</description>
            <pubDate>Thu, 10 Dec 2026 07:00:00 GMT</pubDate>
          </item>
        </channel></rss>"""
        parsed = parse_indeed_rss(rss, "unskilled")
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["source_id"], "indeed_at")
        self.assertEqual(parsed[0]["company"], "Donau Logistik")
        self.assertEqual(parsed[0]["location"], "1220 Wien")

    def test_cv_and_cover_letter_generation_en_and_de_a2(self) -> None:
        save_profile(
            {
                "completed": True,
                "full_name": "Alexey Smirnov",
                "email": "alexey@example.com",
                "phone": "+43 660 111 2233",
                "projects": "PyTorch Image Classifier (JKU Semester Project)",
            },
            self.db_path,
        )
        job_ai = import_job_from_text(
            title="AI Working Student (20h)",
            company="TechWien GmbH",
            location="1020 Wien",
            description="English working language, Python and Machine Learning.",
            db_path=self.db_path,
        )
        app_en = generate_application_for_job(job_ai, language="en", include_ams_note=True, db_path=self.db_path)
        self.assertEqual(app_en["language"], "en")
        self.assertIn("AMS", app_en["cover_letter"])
        self.assertEqual(app_en["cv_json"]["full_name"], "Alexey Smirnov")

        job_clean = import_job_from_text(
            title="Küchenhilfe Teilzeit 20h",
            company="Gasthaus Wien",
            location="1220 Wien",
            description="20 Stunden pro Woche, keine Vorkenntnisse nötig.",
            db_path=self.db_path,
        )
        app_de = generate_application_for_job(job_clean, language="de_a2", include_ams_note=True, db_path=self.db_path)
        self.assertEqual(app_de["language"], "de_a2")
        self.assertIn("ohne Arbeitsmarktprüfung", app_de["cover_letter"])
        self.assertIn("Niveau A2", app_de["cover_letter"])

    def test_catalog_and_telegram_digest(self) -> None:
        self.assertGreaterEqual(len(TOP_30_CATALOG), 35)
        job = import_job_from_text(
            title="AI Intern",
            company="ViennAI",
            location="1020 Wien",
            description="Python, 20h, English.",
            db_path=self.db_path,
        )
        digest = format_morning_digest({"new_jobs": 1, "matched_jobs": 1, "excluded_jobs": 0}, [job])
        self.assertIn("Wien Job Hunter", digest)
        self.assertIn("AI Intern", digest)

    def test_github_portfolio_parser(self) -> None:
        self.assertEqual(extract_github_username("https://github.com/octocat/"), "octocat")
        self.assertEqual(extract_github_username("@octocat"), "octocat")
        sample_repos = [
            {
                "name": "wien-job-hunter",
                "description": "AI job aggregator and CV generator for Vienna",
                "language": "Python",
                "topics": ["ai", "gemini", "sqlite"],
                "stargazers_count": 3,
                "fork": False,
                "archived": False,
                "private": False,
                "html_url": "https://github.com/octocat/wien-job-hunter",
                "pushed_at": "2026-12-10T10:00:00Z",
            },
            {
                "name": "old-fork",
                "description": "Should be skipped",
                "language": "C",
                "fork": True,
                "archived": False,
            },
        ]
        parsed = parse_github_repos(sample_repos)
        self.assertEqual(parsed["selected_count"], 1)
        self.assertIn("Python", parsed["skills"])
        self.assertIn("wien-job-hunter", parsed["projects_text"])

    def test_apply_email_extraction_and_pdf_generation(self) -> None:
        self.assertEqual(
            extract_apply_email("Kontakt: datenschutz@firma.at oder bewerbung@wien-tech.at"),
            "bewerbung@wien-tech.at",
        )
        self.assertEqual(extract_apply_email("noreply@karriere.at"), "")

        job = import_job_from_text(
            title="AI Working Student",
            company="Donau AI GmbH",
            location="1220 Wien",
            description="20h/week, English OK. Send CV to jobs@donau-ai.at",
            db_path=self.db_path,
        )
        self.assertEqual(job["apply_email"], "jobs@donau-ai.at")

        _, _, pdf_path = ensure_application_and_pdf(job["id"], language="en", db_path=self.db_path)
        self.assertTrue(pdf_path.is_file())
        header = pdf_path.read_bytes()[:5]
        self.assertEqual(header, b"%PDF-")
        pdf_path.unlink(missing_ok=True)

    def test_http_handler_endpoints_in_memory(self) -> None:
        """Exercise JobHunterHandler GET/POST/PATCH/DELETE routing directly without binding sockets."""
        import io
        import backend.db as db_mod

        orig_path = db_mod.DB_PATH
        db_mod.DB_PATH = self.db_path
        try:
            def dispatch(method: str, path: str, body: dict | None = None) -> tuple[int, dict | str]:
                raw_body = json.dumps(body).encode("utf-8") if body is not None else b""
                handler = srv.JobHunterHandler.__new__(srv.JobHunterHandler)
                handler.path = path
                handler.command = method
                handler.request_version = "HTTP/1.1"
                handler.headers = {"Content-Length": str(len(raw_body)), "Content-Type": "application/json"}
                handler.rfile = io.BytesIO(raw_body)
                out = io.BytesIO()
                handler.wfile = out
                status_holder = [200]

                def _send_resp(code, message=None):
                    status_holder[0] = int(code)

                handler.send_response = _send_resp
                handler.send_header = lambda k, v: None
                handler.end_headers = lambda: None
                getattr(handler, f"do_{method}")()
                raw_out = out.getvalue().decode("utf-8")
                try:
                    return status_holder[0], json.loads(raw_out)
                except Exception:
                    return status_holder[0], raw_out

            code, data = dispatch("GET", "/api/health")
            self.assertEqual(code, 200)
            self.assertTrue(data["ok"])

            code, html_doc = dispatch("GET", "/")
            self.assertEqual(code, 200)
            self.assertIn("Wien Job Hunter", html_doc)
            self.assertIn("U2 Lina-Loos-Platz", html_doc)

            code, created_resp = dispatch(
                "POST",
                "/api/jobs/import-text",
                {
                    "title": "Python Student Assistant",
                    "company": "TU / Lab Wien",
                    "location": "1040 Wien",
                    "description": "15 hours/week, English speaking team, ML research.",
                },
            )
            self.assertEqual(code, 200)
            created = created_resp["job"]
            self.assertEqual(created["category"], "ai")
            job_id = created["id"]

            code, gen_resp = dispatch(
                "POST",
                f"/api/jobs/{job_id}/generate",
                {"language": "auto", "include_ams_note": True},
            )
            self.assertEqual(code, 200)
            self.assertEqual(gen_resp["application"]["language"], "en")
            self.assertGreater(len(gen_resp["application"]["cover_letter"]), 80)

            code, dash = dispatch("GET", "/api/dashboard")
            self.assertEqual(code, 200)
            self.assertEqual(dash["stats"]["matched"], 1)

            code, srcs = dispatch("GET", "/api/sources")
            self.assertEqual(code, 200)
            self.assertGreaterEqual(len(srcs["catalog"]), 35)
        finally:
            db_mod.DB_PATH = orig_path


if __name__ == "__main__":
    unittest.main(verbosity=2)
