"""Direct Email Application sender (SMTP + real A4 PDF CV) and Portal Quick-Apply helper."""

from __future__ import annotations

import html
import re
import smtplib
import ssl
import subprocess
import tempfile
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from backend.ai_engine import generate_application_for_job
from backend.db import DATA_DIR, get_job, get_profile, get_settings, record_sent_application

try:
    import certifi

    SSL_CONTEXT = ssl.create_default_context(cafile=certifi.where())
except Exception:
    SSL_CONTEXT = ssl.create_default_context()

EXPORTS_DIR = DATA_DIR / "exports"

CHROME_PATHS = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
)

IGNORED_EMAIL_PREFIXES = (
    "noreply", "no-reply", "donotreply", "datenschutz", "privacy", "dsgvo", "gdpr",
    "legal", "abuse", "webmaster", "support@", "impressum",
)
IGNORED_EMAIL_DOMAINS = (
    "karriere.at", "willhaben.at", "hokify.at", "jobs.at", "stepstone.at",
    "indeed.com", "linkedin.com", "xing.com", "sentry.io", "example.com", "w3.org",
)
PREFERRED_EMAIL_PREFIXES = (
    "bewerbung", "jobs", "job", "karriere", "career", "careers", "hr", "recruiting", "personal", "office", "info",
)


def extract_apply_email(text: str) -> str:
    """Find the most likely employer application email address inside job text."""
    if not text:
        return ""
    found = re.findall(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,12}\b", text)
    candidates: list[str] = []
    seen: set[str] = set()
    for raw in found:
        em = raw.strip().lower().rstrip(".,;:")
        if em in seen:
            continue
        seen.add(em)
        local, _, domain = em.partition("@")
        if any(local.startswith(p.rstrip("@")) for p in IGNORED_EMAIL_PREFIXES):
            continue
        if any(domain == d or domain.endswith("." + d) for d in IGNORED_EMAIL_DOMAINS):
            continue
        candidates.append(em)

    if not candidates:
        return ""
    # Prefer bewerbung@, jobs@, hr@, recruiting@, office@
    for pref in PREFERRED_EMAIL_PREFIXES:
        for em in candidates:
            if em.split("@", 1)[0].startswith(pref):
                return em
    return candidates[0]


def default_email_subject(job: dict[str, Any], profile: dict[str, Any], language: str = "de_a2") -> str:
    name = (profile.get("full_name") or "").strip()
    title = (job.get("title") or "Stelle").strip()
    if language == "en":
        return f"Application: {title}" + (f" — {name}" if name else "")
    return f"Bewerbung als {title}" + (f" — {name}" if name else "")


def render_cv_standalone_html(cv: dict[str, Any], language: str = "de_a2") -> str:
    is_en = language == "en"
    labels = (
        {
            "doc_title": "Curriculum Vitae",
            "summary": "Profile",
            "skills": "Key Skills",
            "education": "Education",
            "projects": "Projects",
            "experience": "Experience",
            "languages": "Languages",
            "availability": "Availability & Work Permit",
        }
        if is_en
        else {
            "doc_title": "Lebenslauf",
            "summary": "Kurzprofil",
            "skills": "Kompetenzen & Stärken",
            "education": "Ausbildung",
            "projects": "Projekte",
            "experience": "Praxiserfahrung",
            "languages": "Sprachkenntnisse",
            "availability": "Verfügbarkeit & Aufenthaltstitel",
        }
    )

    e = html.escape
    contacts = [
        cv.get("address") or "",
        cv.get("phone") or "",
        cv.get("email") or "",
        f"Geb.: {cv['birth_date']}" if cv.get("birth_date") and not is_en else (f"DOB: {cv['birth_date']}" if cv.get("birth_date") else ""),
        cv.get("nationality") or "",
        cv.get("github_url") or "",
        cv.get("linkedin_url") or "",
    ]
    contacts_html = " &nbsp;·&nbsp; ".join(e(c) for c in contacts if c)

    photo_html = (
        f'<img class="photo" src="{e(cv["photo_data_url"])}" alt="Photo" />'
        if cv.get("photo_data_url")
        else ""
    )

    edu_html = "".join(
        f"""
        <div class="entry">
          <div class="entry-head"><strong>{e(str(ed.get("institution") or ""))}</strong><span class="period">{e(str(ed.get("period") or ""))}</span></div>
          <div>{e(str(ed.get("details") or ""))}</div>
        </div>
        """
        for ed in (cv.get("education") or [])
    )

    skills_html = "".join(f'<span class="skill">{e(str(s))}</span>' for s in (cv.get("skills") or []))

    proj_items = cv.get("projects") or []
    proj_html = (
        f'<section><h2>{labels["projects"]}</h2><ul>'
        + "".join(f"<li>{e(str(p))}</li>" for p in proj_items)
        + "</ul></section>"
        if proj_items
        else ""
    )

    exp_items = cv.get("experience") or []
    exp_html = (
        f'<section><h2>{labels["experience"]}</h2><ul>'
        + "".join(f"<li>{e(str(x))}</li>" for x in exp_items)
        + "</ul></section>"
        if exp_items
        else ""
    )

    langs_html = "".join(
        f'<div><strong>{e(str(l.get("name") or ""))}:</strong> {e(str(l.get("level") or ""))}</div>'
        for l in (cv.get("languages") or [])
    )

    permit_html = (
        f'<div class="permit">{e(str(cv.get("work_permit") or ""))}</div>'
        if cv.get("work_permit")
        else ""
    )

    return f"""<!DOCTYPE html>
<html lang="{'en' if is_en else 'de'}">
<head>
<meta charset="UTF-8" />
<title>{labels['doc_title']} — {e(str(cv.get('full_name') or ''))}</title>
<style>
  @page {{ size: A4; margin: 14mm 15mm; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Helvetica Neue", Arial, sans-serif;
    color: #0f172a;
    font-size: 10.5pt;
    line-height: 1.45;
    margin: 0;
  }}
  header {{
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 16px;
    border-bottom: 2px solid #1e293b;
    padding-bottom: 10px;
    margin-bottom: 14px;
  }}
  h1 {{ margin: 0; font-size: 20pt; letter-spacing: -0.3px; }}
  .headline {{ color: #3730a3; font-weight: 600; font-size: 11pt; margin-top: 2px; }}
  .contacts {{ color: #475569; font-size: 9pt; margin-top: 6px; }}
  .photo {{ width: 76px; height: 96px; object-fit: cover; border-radius: 6px; border: 1px solid #cbd5e1; }}
  section {{ margin-bottom: 12px; }}
  h2 {{
    font-size: 9.5pt;
    text-transform: uppercase;
    letter-spacing: 0.7px;
    color: #3730a3;
    border-bottom: 1px solid #e2e8f0;
    padding-bottom: 3px;
    margin: 0 0 6px;
  }}
  .entry {{ margin-bottom: 6px; }}
  .entry-head {{ display: flex; justify-content: space-between; gap: 10px; }}
  .period {{ color: #64748b; font-size: 9.5pt; }}
  .skills {{ display: flex; flex-wrap: wrap; gap: 5px; }}
  .skill {{
    background: #f1f5f9;
    border: 1px solid #cbd5e1;
    border-radius: 4px;
    padding: 2px 7px;
    font-size: 9.2pt;
    font-weight: 600;
  }}
  ul {{ margin: 0; padding-left: 18px; }}
  li {{ margin-bottom: 4px; }}
  .langs {{ display: grid; grid-template-columns: 1fr 1fr; gap: 4px 16px; }}
  .permit {{
    margin-top: 6px;
    padding: 6px 10px;
    background: #f8fafc;
    border-left: 3px solid #3730a3;
    font-size: 9.5pt;
    color: #334155;
  }}
</style>
</head>
<body>
  <header>
    <div>
      <h1>{e(str(cv.get('full_name') or 'Vorname Nachname'))}</h1>
      <div class="headline">{e(str(cv.get('headline') or ''))}</div>
      <div class="contacts">{contacts_html}</div>
    </div>
    {photo_html}
  </header>
  {'<section><h2>' + labels['summary'] + '</h2><div>' + e(str(cv.get('summary') or '')) + '</div></section>' if cv.get('summary') else ''}
  <section><h2>{labels['education']}</h2>{edu_html}</section>
  <section><h2>{labels['skills']}</h2><div class="skills">{skills_html}</div></section>
  {proj_html}
  {exp_html}
  <section><h2>{labels['languages']}</h2><div class="langs">{langs_html}</div></section>
  <section><h2>{labels['availability']}</h2><div>{e(str(cv.get('availability') or ''))}</div>{permit_html}</section>
</body>
</html>
"""


def _write_fallback_pdf(cv: dict[str, Any], out_path: Path) -> Path:
    """Pure-Python minimal PDF 1.4 fallback using Helvetica (WinAnsiEncoding for EN/DE umlauts)."""
    lines: list[tuple[str, bool]] = [
        (str(cv.get("full_name") or "Vorname Nachname"), True),
        (str(cv.get("headline") or ""), False),
        (" | ".join(x for x in (cv.get("address"), cv.get("phone"), cv.get("email")) if x), False),
        ("", False),
        ("PROFILE / KURZPROFIL", True),
        (str(cv.get("summary") or ""), False),
        ("", False),
        ("EDUCATION / AUSBILDUNG", True),
    ]
    for ed in cv.get("education") or []:
        lines.append((f"- {ed.get('institution', '')} ({ed.get('period', '')}): {ed.get('details', '')}", False))
    lines.append(("", False))
    lines.append(("SKILLS / KOMPETENZEN", True))
    lines.append((", ".join(str(s) for s in (cv.get("skills") or [])), False))
    if cv.get("projects"):
        lines.append(("", False))
        lines.append(("PROJECTS / PROJEKTE", True))
        for p in cv["projects"]:
            lines.append((f"- {p}", False))
    if cv.get("experience"):
        lines.append(("", False))
        lines.append(("EXPERIENCE / PRAXISERFAHRUNG", True))
        for x in cv["experience"]:
            lines.append((f"- {x}", False))
    lines.append(("", False))
    lines.append(("LANGUAGES / SPRACHKENNTNISSE", True))
    for l in cv.get("languages") or []:
        lines.append((f"- {l.get('name', '')}: {l.get('level', '')}", False))
    lines.append(("", False))
    lines.append(("AVAILABILITY / VERFÜGBARKEIT", True))
    lines.append((str(cv.get("availability") or ""), False))
    if cv.get("work_permit"):
        lines.append((str(cv["work_permit"]), False))

    # Wrap lines to ~88 chars
    wrapped: list[tuple[str, bool]] = []
    for text, bold in lines:
        if not text:
            wrapped.append(("", False))
            continue
        words = text.split()
        cur = ""
        for w in words:
            if len(cur) + len(w) + 1 <= 88:
                cur = f"{cur} {w}".strip()
            else:
                wrapped.append((cur, bold))
                cur = w
        if cur:
            wrapped.append((cur, bold))

    def _pdf_escape(s: str) -> bytes:
        raw = s.encode("cp1252", errors="replace")
        out = bytearray()
        for b in raw:
            if b in (40, 41, 92):  # ( ) \
                out.append(92)
            out.append(b)
        return bytes(out)

    content_parts = [b"BT\n"]
    y = 790
    for idx, (line, bold) in enumerate(wrapped[:52]):
        size = 16 if idx == 0 else (11 if bold else 10)
        font = b"/F2" if bold else b"/F1"
        if line:
            content_parts.append(
                font + f" {size} Tf 1 0 0 1 48 {y} Tm (".encode("ascii") + _pdf_escape(line) + b") Tj\n"
            )
        y -= 18 if idx == 0 else (15 if bold else 13)
        if y < 48:
            break
    content_parts.append(b"ET\n")
    stream = b"".join(content_parts)

    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> /Contents 6 0 R >> endobj\n",
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >> endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >> endobj\n",
        f"6 0 obj << /Length {len(stream)} >> stream\n".encode("ascii") + stream + b"endstream endobj\n",
    ]
    buf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(buf))
        buf.extend(obj)
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(bytes(buf))
    return out_path


def export_cv_pdf(cv: dict[str, Any], language: str, filename_stem: str) -> Path:
    """Render CV to a real A4 PDF using local Chrome headless (or pure-Python fallback)."""
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    safe_stem = re.sub(r"[^A-Za-z0-9_\-]+", "_", filename_stem).strip("_")[:60] or "Lebenslauf"
    pdf_path = EXPORTS_DIR / f"{safe_stem}.pdf"

    chrome_bin = next((p for p in CHROME_PATHS if Path(p).is_file()), None)
    if chrome_bin:
        html_doc = render_cv_standalone_html(cv, language=language)
        with tempfile.NamedTemporaryFile("w", suffix=".html", encoding="utf-8", delete=False) as tmp:
            tmp.write(html_doc)
            tmp_html = Path(tmp.name)
        try:
            proc = subprocess.run(
                [
                    chrome_bin,
                    "--headless=new",
                    "--disable-gpu",
                    "--no-sandbox",
                    "--no-pdf-header-footer",
                    f"--print-to-pdf={pdf_path}",
                    tmp_html.as_uri(),
                ],
                capture_output=True,
                timeout=20,
                check=False,
            )
            if proc.returncode == 0 and pdf_path.exists() and pdf_path.stat().st_size > 1000:
                return pdf_path
        except Exception:
            pass
        finally:
            try:
                tmp_html.unlink(missing_ok=True)
            except Exception:
                pass

    return _write_fallback_pdf(cv, pdf_path)


def ensure_application_and_pdf(
    job_id: int,
    language: str = "auto",
    include_ams_note: bool = True,
    db_path=None,
) -> tuple[dict[str, Any], dict[str, Any], Path]:
    job = get_job(job_id, db_path)
    if not job:
        raise ValueError("Вакансия не найдена")
    apps = job.get("applications") or []
    if apps:
        app = apps[0]
    else:
        app = generate_application_for_job(job, language=language, include_ams_note=include_ams_note, db_path=db_path)

    profile = get_profile(db_path)
    full_name = profile.get("full_name") or "Candidate"
    stem = f"Lebenslauf_{full_name}_{job_id}"
    pdf_path = export_cv_pdf(app["cv_json"], app["language"], stem)
    return job, app, pdf_path


def _send_smtp(
    settings: dict[str, Any],
    sender_name: str,
    to_email: str,
    subject: str,
    body_text: str,
    pdf_path: Path | None = None,
    attachment_name: str = "Lebenslauf.pdf",
) -> None:
    host = (settings.get("smtp_host") or "").strip()
    port = int(settings.get("smtp_port") or 465)
    user = (settings.get("smtp_user") or "").strip()
    password = (settings.get("smtp_password") or "").strip()
    use_ssl = bool(settings.get("smtp_use_ssl", True))

    if not host or not user or not password:
        raise ValueError(
            "Для автоотправки на Email укажи SMTP-данные (например, Gmail + Пароль приложения) во вкладке «⚙️ Настройки»."
        )

    msg = EmailMessage()
    msg["From"] = f"{sender_name} <{user}>" if sender_name else user
    msg["To"] = to_email.strip()
    msg["Reply-To"] = user
    msg["Subject"] = subject.strip()
    msg.set_content(body_text)

    if pdf_path and pdf_path.is_file():
        msg.add_attachment(
            pdf_path.read_bytes(),
            maintype="application",
            subtype="pdf",
            filename=attachment_name,
        )

    if use_ssl or port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=20, context=SSL_CONTEXT) as srv:
            srv.login(user, password)
            srv.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=20) as srv:
            srv.ehlo()
            srv.starttls(context=SSL_CONTEXT)
            srv.ehlo()
            srv.login(user, password)
            srv.send_message(msg)


def test_smtp_connection(override_settings: dict[str, Any] | None = None, db_path=None) -> dict[str, Any]:
    settings = get_settings(db_path)
    if override_settings:
        settings.update({k: v for k, v in override_settings.items() if v not in (None, "")})
    profile = get_profile(db_path)
    target = (profile.get("email") or settings.get("smtp_user") or "").strip()
    if not target:
        return {"ok": False, "message": "Укажи SMTP Email (логин) для отправки тестового письма"}
    try:
        _send_smtp(
            settings=settings,
            sender_name=profile.get("full_name") or "Wien Job Hunter",
            to_email=target,
            subject="Wien Job Hunter — Проверка отправки заявок",
            body_text=(
                "Почта успешно настроена!\n\n"
                "Теперь ты можешь в 1 клик отправлять заявки (сопроводительное письмо + PDF-резюме) "
                "напрямую работодателям из Wien Job Hunter."
            ),
        )
        return {"ok": True, "message": f"Тестовое письмо отправлено на {target}!"}
    except Exception as e:
        return {"ok": False, "message": f"Ошибка SMTP: {e}"}


def send_job_application_email(
    job_id: int,
    to_email: str,
    subject: str = "",
    cover_letter: str = "",
    language: str = "auto",
    include_ams_note: bool = True,
    db_path=None,
) -> dict[str, Any]:
    recipient = (to_email or "").strip()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", recipient):
        raise ValueError("Укажи корректный email работодателя")

    job, app, pdf_path = ensure_application_and_pdf(
        job_id=job_id, language=language, include_ams_note=include_ams_note, db_path=db_path
    )
    settings = get_settings(db_path)
    profile = get_profile(db_path)

    final_subject = (subject or "").strip() or default_email_subject(job, profile, app["language"])
    final_body = (cover_letter or "").strip() or app["cover_letter"]
    safe_name = re.sub(r"[^A-Za-z0-9_\-]+", "_", (profile.get("full_name") or "Candidate")).strip("_") or "Candidate"
    attach_name = f"CV_{safe_name}.pdf" if app["language"] == "en" else f"Lebenslauf_{safe_name}.pdf"

    _send_smtp(
        settings=settings,
        sender_name=profile.get("full_name") or "",
        to_email=recipient,
        subject=final_subject,
        body_text=final_body,
        pdf_path=pdf_path,
        attachment_name=attach_name,
    )

    record_sent_application(
        job_id=job_id,
        method="email",
        recipient=recipient,
        subject=final_subject,
        pdf_path=str(pdf_path),
        db_path=db_path,
    )
    return {
        "ok": True,
        "recipient": recipient,
        "subject": final_subject,
        "pdf_filename": attach_name,
        "message": f"Заявка и PDF-резюме ({attach_name}) отправлены на {recipient}!",
    }
