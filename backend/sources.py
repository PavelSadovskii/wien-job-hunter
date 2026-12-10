"""Multi-source job fetcher for Top-30 Austrian job portals + international remote AI boards."""

from __future__ import annotations

import hashlib
import html as html_lib
import json
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from html.parser import HTMLParser
from typing import Any

from backend.db import (
    create_scan_run,
    finish_scan_run,
    get_settings,
    list_exclusions,
    upsert_job,
)
from backend.filters import evaluate_job

try:
    import certifi

    SSL_CONTEXT = ssl.create_default_context(cafile=certifi.where())
except Exception:
    SSL_CONTEXT = ssl.create_default_context()

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# Complete catalog of Top-30 Austrian Job Sites + 6 International Remote AI/Tech Boards
TOP_30_CATALOG: list[dict[str, Any]] = [
    # --- Direct automated Austrian connectors ---
    {"id": "karriere_at", "name": "karriere.at", "region": "Австрия / Вена", "focus": "Все + IT/AI + Teilzeit", "mode": "auto", "url_ai": "https://www.karriere.at/jobs/artificial-intelligence-python-student/wien?employmentTypes=Teilzeit", "url_unskilled": "https://www.karriere.at/jobs/hilfskraft-lager-reinigung/wien?employmentTypes=Teilzeit"},
    {"id": "willhaben_jobs", "name": "willhaben.at Jobs", "region": "Австрия / Вена", "focus": "Локальные + без опыта + Teilzeit", "mode": "auto", "url_ai": "https://www.willhaben.at/iad/jobs/arbeitsmarkt/wien?keyword=python+student", "url_unskilled": "https://www.willhaben.at/iad/jobs/arbeitsmarkt/wien?keyword=teilzeit+reinigung+lager"},
    {"id": "indeed_at", "name": "Indeed.at", "region": "Австрия / Вена", "focus": "Все вакансии (AI + без опыта)", "mode": "auto", "url_ai": "https://at.indeed.com/jobs?q=AI+OR+Python+intern+OR+student&l=Wien", "url_unskilled": "https://at.indeed.com/jobs?q=Abw%C3%A4scher+OR+Reinigung+OR+Lager+OR+Bauhelfer+Teilzeit+-Verk%C3%A4ufer+-Kassa&l=Wien"},
    {"id": "jobs_at", "name": "jobs.at", "region": "Австрия / Вена", "focus": "Все + Teilzeit + Student", "mode": "auto", "url_ai": "https://www.jobs.at/j/python-ai-student?loc=Wien", "url_unskilled": "https://www.jobs.at/j/teilzeit-lager-reinigung?loc=Wien"},
    {"id": "hokify_at", "name": "hokify.at", "region": "Австрия / Вена", "focus": "Гастро / Склад / Уборка / Стройка", "mode": "auto", "url_ai": "https://hokify.at/jobs/wien/it", "url_unskilled": "https://hokify.at/jobs/wien/teilzeit"},
    {"id": "unijobs_at", "name": "unijobs.at", "region": "Австрия / Вена", "focus": "Студенты / 20ч / Стажировки", "mode": "auto", "url_ai": "https://www.unijobs.at/jobs/wien?q=IT+AI+Data", "url_unskilled": "https://www.unijobs.at/jobs/wien"},
    {"id": "devjobs_at", "name": "devjobs.at", "region": "Австрия / Вена", "focus": "IT / AI / English-friendly", "mode": "auto", "url_ai": "https://devjobs.at/jobs/location/wien", "url_unskilled": "https://devjobs.at/jobs/location/wien"},
    {"id": "jobswien_at", "name": "jobswien.at", "region": "Вена", "focus": "Локальные вакансии Вены", "mode": "auto", "url_ai": "https://www.jobswien.at/jobs?q=IT+Student", "url_unskilled": "https://www.jobswien.at/jobs?q=Teilzeit"},
    {"id": "metajob_at", "name": "metajob.at", "region": "Австрия (метапоиск)", "focus": "Агрегатор ~15 сайтов AT", "mode": "auto", "url_ai": "https://www.metajob.at/wien/python+student", "url_unskilled": "https://www.metajob.at/wien/hilfskraft+teilzeit"},
    {"id": "derstandard_jobs", "name": "derStandard Karriere", "region": "Австрия / Вена", "focus": "IT / Офис / Стажировки", "mode": "auto", "url_ai": "https://jobs.derstandard.at/jobs/wien?q=AI+Python+Data", "url_unskilled": "https://jobs.derstandard.at/jobs/wien?q=Teilzeit"},
    {"id": "studentjob_at", "name": "StudentJob.at", "region": "Австрия / Вена", "focus": "Студенческая работа и подработка", "mode": "auto", "url_ai": "https://www.studentjob.at/stellenangebote/wien/it", "url_unskilled": "https://www.studentjob.at/stellenangebote/wien"},
    # --- Official API Aggregators (free API key unlocks StepStone, Indeed, AMS, Monster, Kurier, Krone...) ---
    {"id": "adzuna_at", "name": "Adzuna Austria API", "region": "Австрия (агрегатор)", "focus": "Сводит AMS, StepStone, Monster и др.", "mode": "api_key", "url_ai": "https://www.adzuna.at/search?q=python+ai+intern&loc=Wien", "url_unskilled": "https://www.adzuna.at/search?q=teilzeit+lager+reinigung&loc=Wien"},
    {"id": "jooble_at", "name": "Jooble Austria API", "region": "Австрия (агрегатор)", "focus": "Сводит топ-30 сайтов Австрии", "mode": "api_key", "url_ai": "https://at.jooble.org/SearchResult?rgns=Wien&ukw=ai+python+intern", "url_unskilled": "https://at.jooble.org/SearchResult?rgns=Wien&ukw=teilzeit+hilfskraft"},
    # --- Open Remote AI / Tech APIs (no API key needed) ---
    {"id": "arbeitnow", "name": "Arbeitnow (EU/DACH + Remote)", "region": "Европа / Remote", "focus": "English / IT / AI / Visa-friendly", "mode": "auto", "url_ai": "https://www.arbeitnow.com/english-speaking-jobs", "url_unskilled": "https://www.arbeitnow.com/"},
    {"id": "remotive", "name": "Remotive", "region": "Мир / Remote", "focus": "Remote AI / Data / Dev", "mode": "auto", "url_ai": "https://remotive.com/remote-jobs/software-dev", "url_unskilled": "https://remotive.com/"},
    {"id": "himalayas", "name": "Himalayas", "region": "Мир / Remote", "focus": "Remote Entry-level / AI / Intern", "mode": "auto", "url_ai": "https://himalayas.app/jobs/ai", "url_unskilled": "https://himalayas.app/jobs"},
    {"id": "jobicy", "name": "Jobicy Europe", "region": "Европа / Remote", "focus": "Remote Data / AI / Engineering", "mode": "auto", "url_ai": "https://jobicy.com/jobs-europe", "url_unskilled": "https://jobicy.com/"},
    {"id": "remoteok", "name": "Remote OK", "region": "Мир / Remote", "focus": "Remote AI / ML / Python", "mode": "auto", "url_ai": "https://remoteok.com/remote-ai-jobs", "url_unskilled": "https://remoteok.com/"},
    {"id": "weworkremotely", "name": "We Work Remotely", "region": "Мир / Remote", "focus": "Remote Programming / AI", "mode": "auto", "url_ai": "https://weworkremotely.com/categories/remote-programming-jobs", "url_unskilled": "https://weworkremotely.com/"},
    # --- Remaining Top-30 Austrian Portals (quick pre-filtered links + 1-click URL import) ---
    {"id": "ams_ejobroom", "name": "AMS eJob-Room (alle jobs)", "region": "Австрия / Вена", "focus": "Официальная биржа труда Австрии", "mode": "quick_link", "url_ai": "https://jobs.ams.at/public/emps/jobs?query=Python+AI&location=Wien", "url_unskilled": "https://jobs.ams.at/public/emps/jobs?query=Reinigung+Lager+K%C3%BCchenhilfe&location=Wien"},
    {"id": "stepstone_at", "name": "StepStone.at", "region": "Австрия / Вена", "focus": "Крупные компании / IT / English", "mode": "quick_link", "url_ai": "https://www.stepstone.at/jobs/working-student-ai-python/in-wien", "url_unskilled": "https://www.stepstone.at/jobs/teilzeit-lager-reinigung/in-wien"},
    {"id": "linkedin_at", "name": "LinkedIn Wien", "region": "Вена / Remote", "focus": "IT / AI / Internships (много EN)", "mode": "quick_link", "url_ai": "https://www.linkedin.com/jobs/search/?keywords=AI%20OR%20Machine%20Learning%20intern%20OR%20working%20student&location=Vienna%2C%20Austria", "url_unskilled": "https://www.linkedin.com/jobs/search/?keywords=part%20time%20english&location=Vienna%2C%20Austria"},
    {"id": "xing_at", "name": "XING Jobs AT", "region": "Австрия / Вена", "focus": "DACH IT / Werkstudent", "mode": "quick_link", "url_ai": "https://www.xing.com/jobs/search?keywords=Werkstudent+AI+Python&location=Wien", "url_unskilled": "https://www.xing.com/jobs/search?keywords=Teilzeit&location=Wien"},
    {"id": "monster_at", "name": "Monster.at", "region": "Австрия / Вена", "focus": "Общий портал", "mode": "quick_link", "url_ai": "https://www.monster.at/jobs/suche?q=Python+AI&where=Wien", "url_unskilled": "https://www.monster.at/jobs/suche?q=Teilzeit+Lager&where=Wien"},
    {"id": "kurier_jobs", "name": "Kurier Jobs (job.kurier.at)", "region": "Австрия / Вена", "focus": "Венские и региональные вакансии", "mode": "quick_link", "url_ai": "https://www.karriere.at/jobs/it/wien", "url_unskilled": "https://www.karriere.at/jobs/teilzeit/wien"},
    {"id": "krone_jobs", "name": "Krone Jobs", "region": "Австрия / Вена", "focus": "Массовый найм / Гастро / Склад", "mode": "quick_link", "url_ai": "https://jobs.krone.at/jobs/wien?q=IT", "url_unskilled": "https://jobs.krone.at/jobs/wien?q=Teilzeit"},
    {"id": "epunkt_at", "name": "epunkt", "region": "Австрия / Вена", "focus": "IT / Tech рекрутинг (часто EN)", "mode": "quick_link", "url_ai": "https://www.epunkt.com/jobs/?location=Wien&q=Python+AI+Data", "url_unskilled": "https://www.epunkt.com/jobs/?location=Wien"},
    {"id": "wearedevelopers", "name": "WeAreDevelopers", "region": "Вена / Европа", "focus": "IT / AI разработчики (EN)", "mode": "quick_link", "url_ai": "https://www.wearedevelopers.com/en/jobs?location=Vienna", "url_unskilled": "https://www.wearedevelopers.com/en/jobs?location=Vienna"},
    {"id": "itstellen_at", "name": "ITstellen.at", "region": "Австрия / Вена", "focus": "IT и Data вакансии", "mode": "quick_link", "url_ai": "https://www.itstellen.at/jobs/wien", "url_unskilled": "https://www.itstellen.at/jobs/wien"},
    {"id": "gastrojobs_at", "name": "Gastrojobs.at", "region": "Австрия / Вена", "focus": "Посудомойщик / Кухня / Отели", "mode": "quick_link", "url_ai": "https://www.gastrojobs.at/jobs/wien", "url_unskilled": "https://www.gastrojobs.at/jobs/wien/abwaescher-kuechenhilfe"},
    {"id": "rollingpin_at", "name": "Rolling Pin Jobs", "region": "Австрия / Вена", "focus": "Отели / Рестораны / Кухня", "mode": "quick_link", "url_ai": "https://www.rollingpin.at/jobs/wien", "url_unskilled": "https://www.rollingpin.at/jobs/wien/stewarding-abwasch"},
    {"id": "staff24_at", "name": "Staff24 / Studitemps", "region": "Вена", "focus": "Гибкие подработки для студентов", "mode": "quick_link", "url_ai": "https://www.staff24.com/jobs/", "url_unskilled": "https://www.staff24.com/jobs/"},
    {"id": "oeh_jku", "name": "ÖH JKU & ÖH Jobbörse", "region": "Австрия / Студенты", "focus": "Университетская биржа (лояльны к EN)", "mode": "quick_link", "url_ai": "https://www.oeh.jku.at/jobboerse", "url_unskilled": "https://www.oeh.jku.at/jobboerse"},
    {"id": "talent_at", "name": "Talent.com AT", "region": "Австрия / Вена", "focus": "Агрегатор вакансий AT", "mode": "quick_link", "url_ai": "https://at.talent.com/jobs?k=AI+Python+Student&l=Wien", "url_unskilled": "https://at.talent.com/jobs?k=Reinigung+Lager+Teilzeit&l=Wien"},
    {"id": "careerjet_at", "name": "Careerjet.at", "region": "Австрия / Вена", "focus": "Метапоиск по Австрии", "mode": "quick_link", "url_ai": "https://www.careerjet.at/stellenangebote?s=AI+Python+Student&l=Wien", "url_unskilled": "https://www.careerjet.at/stellenangebote?s=Hilfskraft+Teilzeit&l=Wien"},
    {"id": "jobrapido_at", "name": "Jobrapido AT", "region": "Австрия / Вена", "focus": "Агрегатор вакансий AT", "mode": "quick_link", "url_ai": "https://at.jobrapido.com/?w=python+student&l=wien", "url_unskilled": "https://at.jobrapido.com/?w=reinigung+lager+teilzeit&l=wien"},
    {"id": "glassdoor_at", "name": "Glassdoor AT", "region": "Австрия / Вена", "focus": "Международные компании в Вене (EN)", "mode": "quick_link", "url_ai": "https://www.glassdoor.at/Job/vienna-artificial-intelligence-intern-jobs-SRCH_IL.0,6_IC2279209_KO7,37.htm", "url_unskilled": "https://www.glassdoor.at/Job/vienna-part-time-jobs-SRCH_IL.0,6_IC2279209_KO7,16.htm"},
    {"id": "talto_at", "name": "Talto.com", "region": "Австрия / Вена", "focus": "Студенческие стажировки (Praktika)", "mode": "quick_link", "url_ai": "https://www.talto.com/jobs?location=Wien&field=it", "url_unskilled": "https://www.talto.com/jobs?location=Wien"},
]


class _TextStripper(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip = False
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style", "noscript", "svg"):
            self._skip = True
        elif tag in ("p", "br", "li", "div", "h1", "h2", "h3", "h4", "tr"):
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "noscript", "svg"):
            self._skip = False

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self._parts.append(data)

    def get_text(self) -> str:
        raw = html_lib.unescape("".join(self._parts))
        lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in raw.splitlines()]
        return "\n".join(ln for ln in lines if ln)


def strip_html(raw_html: str) -> str:
    if not raw_html:
        return ""
    parser = _TextStripper()
    try:
        parser.feed(raw_html)
        return parser.get_text()
    except Exception:
        return html_lib.unescape(re.sub(r"<[^>]+>", " ", raw_html)).strip()


def make_external_id(source_id: str, unique_key: str) -> str:
    digest = hashlib.sha1(f"{source_id}:{unique_key}".encode("utf-8", errors="ignore")).hexdigest()[:20]
    return f"{source_id}_{digest}"


def http_get(url: str, timeout: int = 12, headers: dict[str, str] | None = None) -> str:
    hdrs = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.7",
        "Accept-Language": "de-AT,de;q=0.9,en;q=0.8",
    }
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CONTEXT) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        return resp.read().decode(charset, errors="replace")


def http_get_json(url: str, timeout: int = 12, headers: dict[str, str] | None = None) -> Any:
    hdrs = {"Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    text = http_get(url, timeout=timeout, headers=hdrs)
    return json.loads(text)


def http_post_json(url: str, payload: dict[str, Any], timeout: int = 15) -> Any:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={
            "User-Agent": USER_AGENT,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CONTEXT) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def extract_json_ld_jobs(page_html: str, source_id: str, source_name: str, base_url: str, category_hint: str = "") -> list[dict[str, Any]]:
    """Extract Schema.org JobPosting objects embedded in any HTML page."""
    jobs: list[dict[str, Any]] = []
    scripts = re.findall(
        r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        page_html,
        flags=re.IGNORECASE | re.DOTALL,
    )
    for raw_json in scripts:
        raw_json = raw_json.strip()
        if not raw_json:
            continue
        try:
            parsed = json.loads(raw_json)
        except Exception:
            continue

        items: list[dict[str, Any]] = []
        if isinstance(parsed, list):
            items = [x for x in parsed if isinstance(x, dict)]
        elif isinstance(parsed, dict):
            if "@graph" in parsed and isinstance(parsed["@graph"], list):
                items = [x for x in parsed["@graph"] if isinstance(x, dict)]
            elif parsed.get("@type") == "ItemList" and isinstance(parsed.get("itemListElement"), list):
                for el in parsed["itemListElement"]:
                    if isinstance(el, dict):
                        item = el.get("item") if isinstance(el.get("item"), dict) else el
                        items.append(item)
            else:
                items = [parsed]

        for obj in items:
            t = obj.get("@type", "")
            types = t if isinstance(t, list) else [t]
            if "JobPosting" not in types:
                continue
            title = str(obj.get("title") or obj.get("name") or "").strip()
            if not title:
                continue
            url = str(obj.get("url") or obj.get("@id") or base_url).strip()
            if url.startswith("/"):
                url = urllib.parse.urljoin(base_url, url)

            org = obj.get("hiringOrganization")
            company = ""
            if isinstance(org, dict):
                company = str(org.get("name") or "").strip()
            elif isinstance(org, str):
                company = org.strip()

            loc = ""
            jl = obj.get("jobLocation")
            if isinstance(jl, list) and jl:
                jl = jl[0]
            if isinstance(jl, dict):
                addr = jl.get("address")
                if isinstance(addr, dict):
                    parts = [
                        str(addr.get("postalCode") or "").strip(),
                        str(addr.get("addressLocality") or "").strip(),
                        str(addr.get("streetAddress") or "").strip(),
                    ]
                    loc = " ".join(p for p in parts if p)
                elif isinstance(addr, str):
                    loc = addr.strip()

            is_remote = str(obj.get("jobLocationType") or "").upper() == "TELECOMMUTE"
            desc = strip_html(str(obj.get("description") or ""))
            emp = obj.get("employmentType")
            if isinstance(emp, list):
                emp = ", ".join(str(x) for x in emp)
            else:
                emp = str(emp or "")

            salary_text = ""
            sal = obj.get("baseSalary")
            if isinstance(sal, dict):
                val = sal.get("value")
                cur = sal.get("currency") or "EUR"
                if isinstance(val, dict):
                    mn = val.get("minValue") or val.get("value")
                    mx = val.get("maxValue")
                    if mn and mx:
                        salary_text = f"{mn}–{mx} {cur}"
                    elif mn:
                        salary_text = f"{mn} {cur}"
                elif val:
                    salary_text = f"{val} {cur}"

            jobs.append(
                {
                    "external_id": make_external_id(source_id, url or f"{title}:{company}"),
                    "source_id": source_id,
                    "source_name": source_name,
                    "title": html_lib.unescape(title),
                    "company": html_lib.unescape(company),
                    "location": html_lib.unescape(loc) or ("Remote" if is_remote else "Wien"),
                    "is_remote": is_remote,
                    "category_hint": category_hint,
                    "employment_type": emp,
                    "salary_text": salary_text,
                    "url": url,
                    "description": desc,
                    "published_at": str(obj.get("datePosted") or ""),
                }
            )
    return jobs


# ---------------------------------------------------------------------------
# Direct Austrian Job Portal Connectors
# ---------------------------------------------------------------------------


def fetch_willhaben_jobs(settings: dict[str, Any]) -> list[dict[str, Any]]:
    """Fetch Vienna jobs from willhaben.at via embedded __NEXT_DATA__ JSON."""
    results: list[dict[str, Any]] = []
    queries: list[tuple[str, str]] = []
    if settings.get("search_ai_enabled", True):
        queries.extend([
            ("https://www.willhaben.at/iad/jobs/arbeitsmarkt/wien?keyword=python", "ai"),
            ("https://www.willhaben.at/iad/jobs/arbeitsmarkt/wien?keyword=student+it", "ai"),
            ("https://www.willhaben.at/iad/jobs/arbeitsmarkt/wien?keyword=data", "ai"),
        ])
    if settings.get("search_unskilled_enabled", True):
        queries.extend([
            ("https://www.willhaben.at/iad/jobs/arbeitsmarkt/wien?keyword=reinigung+teilzeit", "unskilled"),
            ("https://www.willhaben.at/iad/jobs/arbeitsmarkt/wien?keyword=lager+teilzeit", "unskilled"),
            ("https://www.willhaben.at/iad/jobs/arbeitsmarkt/wien?keyword=abwaescher", "unskilled"),
            ("https://www.willhaben.at/iad/jobs/arbeitsmarkt/wien?keyword=kuechenhilfe", "unskilled"),
            ("https://www.willhaben.at/iad/jobs/arbeitsmarkt/wien?keyword=fahrer+teilzeit", "unskilled"),
            ("https://www.willhaben.at/iad/jobs/arbeitsmarkt/wien?keyword=nachtschicht", "unskilled"),
        ])

    seen_urls: set[str] = set()
    for url, cat_hint in queries:
        try:
            page = http_get(url, timeout=12)
        except Exception:
            continue

        # Try JSON-LD first
        for j in extract_json_ld_jobs(page, "willhaben_jobs", "willhaben.at Jobs", "https://www.willhaben.at", cat_hint):
            if j["url"] not in seen_urls:
                seen_urls.add(j["url"])
                results.append(j)

        # Parse __NEXT_DATA__
        m = re.search(r'<script[^>]*id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>', page, flags=re.DOTALL)
        if not m:
            continue
        try:
            data = json.loads(m.group(1))
        except Exception:
            continue

        # Walk JSON recursively to find job entry lists
        def _collect_entries(node: Any) -> None:
            if isinstance(node, dict):
                if "title" in node and ("seoUrl" in node or "jobUrl" in node or "id" in node) and (
                    "companyName" in node or "employer" in node or "locations" in node or "location" in node
                ):
                    title = str(node.get("title") or "").strip()
                    seo = str(node.get("seoUrl") or node.get("jobUrl") or node.get("url") or "").strip()
                    if seo and not seo.startswith("http"):
                        seo = urllib.parse.urljoin("https://www.willhaben.at/iad/jobs/", seo.lstrip("/"))
                    elif not seo and node.get("id"):
                        seo = f"https://www.willhaben.at/iad/jobs/d/{node['id']}"
                    if title and seo and seo not in seen_urls:
                        seen_urls.add(seo)
                        comp = str(node.get("companyName") or (node.get("employer") or {}).get("name") or "").strip()
                        locs = node.get("locations") or node.get("location") or ""
                        if isinstance(locs, list):
                            loc_str = ", ".join(
                                str(x.get("name") or x.get("city") or x) if isinstance(x, dict) else str(x)
                                for x in locs[:3]
                            )
                        elif isinstance(locs, dict):
                            loc_str = str(locs.get("name") or locs.get("city") or "Wien")
                        else:
                            loc_str = str(locs) or "Wien"
                        desc = strip_html(str(node.get("description") or node.get("teaser") or node.get("summary") or ""))
                        sal = str(node.get("salary") or node.get("salaryText") or "")
                        emp = str(node.get("employmentType") or node.get("employmentTypes") or "")
                        results.append(
                            {
                                "external_id": make_external_id("willhaben_jobs", seo),
                                "source_id": "willhaben_jobs",
                                "source_name": "willhaben.at Jobs",
                                "title": title,
                                "company": comp,
                                "location": loc_str or "Wien",
                                "is_remote": False,
                                "category_hint": cat_hint,
                                "employment_type": emp,
                                "salary_text": sal,
                                "url": seo,
                                "description": desc or f"{title} — {comp} ({loc_str})",
                                "published_at": str(node.get("publishedDate") or node.get("createdDate") or ""),
                            }
                        )
                    return
                for v in node.values():
                    _collect_entries(v)
            elif isinstance(node, list):
                for item in node:
                    _collect_entries(item)

        _collect_entries(data)
    return results


def _scrape_karriere_family(
    source_id: str,
    source_name: str,
    base_url: str,
    urls: list[tuple[str, str]],
) -> list[dict[str, Any]]:
    """Generic resilient parser for karriere.at, jobs.at, hokify.at, unijobs.at, devjobs.at, etc."""
    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for url, cat_hint in urls:
        try:
            page = http_get(url, timeout=12)
        except Exception:
            continue

        # 1. Schema.org JobPosting JSON-LD (most reliable when present)
        ld_jobs = extract_json_ld_jobs(page, source_id, source_name, base_url, cat_hint)
        for j in ld_jobs:
            if j["url"] not in seen:
                seen.add(j["url"])
                results.append(j)

        # 2. Try embedded Next.js / Nuxt / Vue state or karriere.at job cards
        if source_id == "karriere_at":
            # karriere.at job links look like /jobs/7412345
            card_blocks = re.findall(
                r'<a[^>]+href=["\'](https://www\.karriere\.at/jobs/\d+[^"\']*|/jobs/\d+[^"\']*)["\'][^>]*>(.*?)</a>',
                page,
                flags=re.IGNORECASE | re.DOTALL,
            )
            for href, inner in card_blocks[:25]:
                full_url = urllib.parse.urljoin(base_url, href.split("?")[0])
                title = strip_html(inner).strip()
                if len(title) < 4 or full_url in seen:
                    continue
                if any(bad in title.lower() for bad in ("jobs ansehen", "alle jobs", "mehr erfahren", "merken")):
                    continue
                seen.add(full_url)
                results.append(
                    {
                        "external_id": make_external_id(source_id, full_url),
                        "source_id": source_id,
                        "source_name": source_name,
                        "title": title[:160],
                        "company": "",
                        "location": "Wien",
                        "is_remote": False,
                        "category_hint": cat_hint,
                        "employment_type": "Teilzeit / Student" if "teilzeit" in url.lower() else "",
                        "salary_text": "",
                        "url": full_url,
                        "description": f"{title} (Wien, источник: {source_name})",
                        "published_at": "",
                    }
                )
        elif source_id in ("jobs_at", "hokify_at", "unijobs_at", "devjobs_at", "jobswien_at", "metajob_at", "derstandard_jobs", "studentjob_at"):
            # Fallback anchor extraction for job detail links
            link_pattern = {
                "jobs_at": r'href=["\']((?:https://www\.jobs\.at)?/j/[^"\']+-\d+[^"\']*)["\'][^>]*>(.*?)</a>',
                "hokify_at": r'href=["\']((?:https://hokify\.at)?/job/[^"\']+)["\'][^>]*>(.*?)</a>',
                "unijobs_at": r'href=["\']((?:https://www\.unijobs\.at)?/job/[^"\']+)["\'][^>]*>(.*?)</a>',
                "devjobs_at": r'href=["\']((?:https://devjobs\.at)?/job/[^"\']+)["\'][^>]*>(.*?)</a>',
                "jobswien_at": r'href=["\']((?:https://www\.jobswien\.at)?/job/[^"\']+)["\'][^>]*>(.*?)</a>',
                "metajob_at": r'href=["\']((?:https://www\.metajob\.at)?/job/[^"\']+)["\'][^>]*>(.*?)</a>',
                "derstandard_jobs": r'href=["\']((?:https://jobs\.derstandard\.at)?/job/[^"\']+)["\'][^>]*>(.*?)</a>',
                "studentjob_at": r'href=["\']((?:https://www\.studentjob\.at)?/stellenangebote/[^"\']+/\d+[^"\']*)["\'][^>]*>(.*?)</a>',
            }.get(source_id)
            if link_pattern:
                for href, inner in re.findall(link_pattern, page, flags=re.IGNORECASE | re.DOTALL)[:20]:
                    full_url = urllib.parse.urljoin(base_url, href)
                    title = strip_html(inner).strip()
                    if len(title) < 4 or full_url in seen:
                        continue
                    seen.add(full_url)
                    results.append(
                        {
                            "external_id": make_external_id(source_id, full_url),
                            "source_id": source_id,
                            "source_name": source_name,
                            "title": title[:160],
                            "company": "",
                            "location": "Wien",
                            "is_remote": False,
                            "category_hint": cat_hint,
                            "employment_type": "",
                            "salary_text": "",
                            "url": full_url,
                            "description": f"{title} (Wien, источник: {source_name})",
                            "published_at": "",
                        }
                    )

    # Enrich up to 6 jobs that have very short descriptions by fetching their detail JSON-LD
    enriched = 0
    for j in results:
        if enriched >= 6:
            break
        if len(j.get("description", "")) < 140 and j.get("url", "").startswith("http"):
            try:
                detail_html = http_get(j["url"], timeout=8)
                det_ld = extract_json_ld_jobs(detail_html, source_id, source_name, base_url, j.get("category_hint", ""))
                if det_ld:
                    d0 = det_ld[0]
                    if d0.get("description"):
                        j["description"] = d0["description"]
                    if d0.get("company"):
                        j["company"] = d0["company"]
                    if d0.get("location"):
                        j["location"] = d0["location"]
                    if d0.get("salary_text"):
                        j["salary_text"] = d0["salary_text"]
                    if d0.get("employment_type"):
                        j["employment_type"] = d0["employment_type"]
                    enriched += 1
            except Exception:
                continue

    return results


def fetch_karriere_at(settings: dict[str, Any]) -> list[dict[str, Any]]:
    urls: list[tuple[str, str]] = []
    if settings.get("search_ai_enabled", True):
        urls.extend([
            ("https://www.karriere.at/jobs/ai-python-student/wien?employmentTypes=Teilzeit", "ai"),
            ("https://www.karriere.at/jobs/machine-learning-data-praktikum/wien", "ai"),
            ("https://www.karriere.at/jobs/working-student-english/wien", "ai"),
        ])
    if settings.get("search_unskilled_enabled", True):
        urls.extend([
            ("https://www.karriere.at/jobs/reinigungskraft/wien?employmentTypes=Teilzeit", "unskilled"),
            ("https://www.karriere.at/jobs/lagermitarbeiter/wien?employmentTypes=Teilzeit", "unskilled"),
            ("https://www.karriere.at/jobs/abwaescher-kuechenhilfe/wien?employmentTypes=Teilzeit", "unskilled"),
            ("https://www.karriere.at/jobs/bauhelfer-hilfsarbeiter/wien", "unskilled"),
            ("https://www.karriere.at/jobs/fahrer-zusteller-nachtschicht/wien?employmentTypes=Teilzeit", "unskilled"),
        ])
    return _scrape_karriere_family("karriere_at", "karriere.at", "https://www.karriere.at", urls)


def fetch_jobs_at(settings: dict[str, Any]) -> list[dict[str, Any]]:
    urls: list[tuple[str, str]] = []
    if settings.get("search_ai_enabled", True):
        urls.append(("https://www.jobs.at/j/python-ai-student?loc=Wien", "ai"))
    if settings.get("search_unskilled_enabled", True):
        urls.append(("https://www.jobs.at/j/teilzeit-lager-reinigung?loc=Wien", "unskilled"))
        urls.append(("https://www.jobs.at/j/kuechenhilfe-abwaescher?loc=Wien", "unskilled"))
    return _scrape_karriere_family("jobs_at", "jobs.at", "https://www.jobs.at", urls)


def fetch_hokify_at(settings: dict[str, Any]) -> list[dict[str, Any]]:
    urls: list[tuple[str, str]] = []
    if settings.get("search_unskilled_enabled", True):
        urls.extend([
            ("https://hokify.at/jobs/wien/reinigung", "unskilled"),
            ("https://hokify.at/jobs/wien/lager", "unskilled"),
            ("https://hokify.at/jobs/wien/kuechenhilfe", "unskilled"),
            ("https://hokify.at/jobs/wien/fahrer", "unskilled"),
            ("https://hokify.at/jobs/wien/nachtschicht", "unskilled"),
            ("https://hokify.at/jobs/wien/teilzeit", "unskilled"),
        ])
    if settings.get("search_ai_enabled", True):
        urls.append(("https://hokify.at/jobs/wien/it", "ai"))
    return _scrape_karriere_family("hokify_at", "hokify.at", "https://hokify.at", urls)


def fetch_unijobs_at(settings: dict[str, Any]) -> list[dict[str, Any]]:
    urls: list[tuple[str, str]] = [
        ("https://www.unijobs.at/jobs/wien", "unskilled"),
        ("https://www.unijobs.at/jobs/wien?q=IT", "ai"),
    ]
    return _scrape_karriere_family("unijobs_at", "unijobs.at", "https://www.unijobs.at", urls)


def fetch_devjobs_at(settings: dict[str, Any]) -> list[dict[str, Any]]:
    if not settings.get("search_ai_enabled", True):
        return []
    urls = [
        ("https://devjobs.at/jobs/location/wien", "ai"),
        ("https://devjobs.at/jobs/python/location/wien", "ai"),
    ]
    return _scrape_karriere_family("devjobs_at", "devjobs.at", "https://devjobs.at", urls)


def parse_indeed_rss(xml_text: str, cat_hint: str = "") -> list[dict[str, Any]]:
    """Parse Indeed Austria RSS XML items into normalized job dictionaries."""
    results: list[dict[str, Any]] = []
    try:
        root = ET.fromstring(xml_text)
    except Exception:
        return results
    for item in root.findall(".//item"):
        raw_title = html_lib.unescape((item.findtext("title") or "").strip())
        link = (item.findtext("link") or "").strip()
        desc = strip_html(item.findtext("description") or "")
        if not raw_title or not link:
            continue
        # Indeed RSS titles often look like "Job Title - Company - 1220 Wien"
        parts = [p.strip() for p in raw_title.split(" - ")]
        title = parts[0]
        company = parts[1] if len(parts) >= 2 else (item.findtext("source") or "").strip()
        loc = parts[2] if len(parts) >= 3 else "Wien"
        results.append(
            {
                "external_id": make_external_id("indeed_at", link),
                "source_id": "indeed_at",
                "source_name": "Indeed.at",
                "title": title,
                "company": company,
                "location": loc or "Wien",
                "is_remote": "remote" in loc.lower(),
                "category_hint": cat_hint,
                "employment_type": "Teilzeit" if "teilzeit" in (title + " " + desc).lower() else "",
                "salary_text": "",
                "url": link,
                "description": desc or raw_title,
                "published_at": (item.findtext("pubDate") or "").strip(),
            }
        )
    return results


def fetch_indeed_at(settings: dict[str, Any]) -> list[dict[str, Any]]:
    """Fetch Vienna listings from Indeed.at via RSS feed + HTML JSON-LD fallback."""
    queries: list[tuple[str, str]] = []
    if settings.get("search_ai_enabled", True):
        queries.extend([
            ("AI OR Python student OR intern", "ai"),
            ("Machine Learning OR Data working student", "ai"),
        ])
    if settings.get("search_unskilled_enabled", True):
        queries.extend([
            ("Abwäscher OR Küchenhilfe Teilzeit -Verkäufer -Kassa", "unskilled"),
            ("Reinigungskraft OR Lagermitarbeiter Teilzeit -Verkäufer", "unskilled"),
            ("Bauhelfer OR Hilfsarbeiter Teilzeit", "unskilled"),
            ("Fahrer OR Zusteller OR Nachtschicht Teilzeit -Verkäufer", "unskilled"),
        ])

    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    last_http_err: Exception | None = None

    for q, cat_hint in queries:
        qs = urllib.parse.urlencode({"q": q, "l": "Wien"})
        # 1. Try Indeed RSS feed first
        got_rss = False
        try:
            rss_xml = http_get(f"https://at.indeed.com/rss?{qs}", timeout=12)
            if "<item>" in rss_xml:
                for j in parse_indeed_rss(rss_xml, cat_hint):
                    if j["url"] not in seen:
                        seen.add(j["url"])
                        results.append(j)
                got_rss = True
        except urllib.error.HTTPError as e:
            last_http_err = e
        except Exception:
            pass

        # 2. Fallback to HTML JSON-LD if RSS returned nothing
        if not got_rss:
            try:
                page = http_get(f"https://at.indeed.com/jobs?{qs}", timeout=12)
                for j in extract_json_ld_jobs(page, "indeed_at", "Indeed.at", "https://at.indeed.com", cat_hint):
                    if j["url"] not in seen:
                        seen.add(j["url"])
                        results.append(j)
            except urllib.error.HTTPError as e:
                last_http_err = e
            except Exception:
                continue

    if not results and last_http_err is not None:
        raise last_http_err
    return results


def fetch_other_at_boards(settings: dict[str, Any]) -> list[dict[str, Any]]:
    """Light sweep across jobswien.at, metajob.at, derstandard.at, studentjob.at."""
    all_jobs: list[dict[str, Any]] = []
    boards = [
        ("jobswien_at", "jobswien.at", "https://www.jobswien.at", [("https://www.jobswien.at/jobs?q=Teilzeit", "unskilled")]),
        ("metajob_at", "metajob.at", "https://www.metajob.at", [("https://www.metajob.at/wien/teilzeit", "unskilled"), ("https://www.metajob.at/wien/python+student", "ai")]),
        ("derstandard_jobs", "derStandard Karriere", "https://jobs.derstandard.at", [("https://jobs.derstandard.at/jobs/wien", "ai")]),
        ("studentjob_at", "StudentJob.at", "https://www.studentjob.at", [("https://www.studentjob.at/stellenangebote/wien", "unskilled")]),
    ]
    for sid, sname, base, urls in boards:
        try:
            all_jobs.extend(_scrape_karriere_family(sid, sname, base, urls))
        except Exception:
            continue
    return all_jobs


# ---------------------------------------------------------------------------
# Open Remote & EU/DACH JSON / RSS APIs (No API Key Needed)
# ---------------------------------------------------------------------------


def _is_relevant_remote_ai(title: str, tags_text: str, description: str) -> bool:
    combined = f" {title} {tags_text} ".lower()
    desc_low = description[:1200].lower()
    # Skip senior/executive-only titles right away for 3rd-semester AI student
    if re.search(r"\b(staff|principal|director|vp |vice president|chief |head of|lead |architect|senior|sr\.)\b", title.lower()):
        return False
    ai_hits = (
        "ai", "machine learning", "ml", "data", "python", "intern", "junior", "entry",
        "graduate", "student", "research", "nlp", "llm", "vision", "prompt", "analytics",
        "developer", "engineer", "qa", "annotation", "trainer",
    )
    if any(k in combined for k in ai_hits):
        # Prefer entry-level / AI / Python / Data
        if any(k in combined for k in ("ai", "machine learning", "ml", "data", "python", "intern", "junior", "entry", "student", "llm", "nlp", "prompt", "trainer", "annotation")):
            return True
        if any(k in desc_low for k in ("python", "machine learning", "artificial intelligence", "intern", "entry-level", "junior")):
            return True
    return False


def fetch_arbeitnow(settings: dict[str, Any]) -> list[dict[str, Any]]:
    """Fetch jobs from Arbeitnow open JSON API (EU/DACH + remote English)."""
    if not settings.get("search_ai_enabled", True) and not settings.get("search_remote_enabled", True):
        return []
    data = http_get_json("https://www.arbeitnow.com/api/job-board-api", timeout=14)
    items = data.get("data") or []
    results: list[dict[str, Any]] = []
    for item in items:
        title = str(item.get("title") or "").strip()
        loc = str(item.get("location") or "").strip()
        is_remote = bool(item.get("remote"))
        tags = " ".join(str(t) for t in (item.get("tags") or []))
        desc = strip_html(str(item.get("description") or ""))
        loc_low = loc.lower()

        is_vienna = "wien" in loc_low or "vienna" in loc_low
        if not is_vienna:
            if not (is_remote and settings.get("search_remote_enabled", True)):
                continue
            if not _is_relevant_remote_ai(title, tags, desc):
                continue

        url = str(item.get("url") or "").strip()
        if not url:
            continue
        results.append(
            {
                "external_id": make_external_id("arbeitnow", str(item.get("slug") or url)),
                "source_id": "arbeitnow",
                "source_name": "Arbeitnow",
                "title": title,
                "company": str(item.get("company_name") or "").strip(),
                "location": loc or ("Remote (EU)" if is_remote else "Wien"),
                "is_remote": is_remote and not is_vienna,
                "category_hint": "ai" if _is_relevant_remote_ai(title, tags, desc) else "unskilled",
                "employment_type": ", ".join(str(x) for x in (item.get("job_types") or [])),
                "salary_text": "",
                "url": url,
                "description": desc,
                "published_at": str(item.get("created_at") or ""),
            }
        )
        if len(results) >= 35:
            break
    return results


def fetch_remotive(settings: dict[str, Any]) -> list[dict[str, Any]]:
    if not settings.get("search_remote_enabled", True):
        return []
    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for url in (
        "https://remotive.com/api/remote-jobs?category=data&limit=30",
        "https://remotive.com/api/remote-jobs?category=software-dev&search=ai&limit=30",
        "https://remotive.com/api/remote-jobs?search=python&limit=25",
    ):
        try:
            data = http_get_json(url, timeout=14)
        except Exception:
            continue
        for item in data.get("jobs") or []:
            jurl = str(item.get("url") or "").strip()
            if not jurl or jurl in seen:
                continue
            title = str(item.get("title") or "").strip()
            region = str(item.get("candidate_required_location") or "Worldwide").strip()
            # Filter out US-only jobs
            reg_low = region.lower()
            if any(us in reg_low for us in ("usa only", "us only", "united states only", "north america only")):
                continue
            tags = " ".join(str(t) for t in (item.get("tags") or []))
            desc = strip_html(str(item.get("description") or ""))
            if not _is_relevant_remote_ai(title, tags, desc):
                continue
            seen.add(jurl)
            results.append(
                {
                    "external_id": make_external_id("remotive", str(item.get("id") or jurl)),
                    "source_id": "remotive",
                    "source_name": "Remotive",
                    "title": title,
                    "company": str(item.get("company_name") or "").strip(),
                    "location": f"Remote ({region})",
                    "is_remote": True,
                    "category_hint": "ai",
                    "employment_type": str(item.get("job_type") or "Remote"),
                    "salary_text": str(item.get("salary") or ""),
                    "url": jurl,
                    "description": desc,
                    "published_at": str(item.get("publication_date") or ""),
                }
            )
    return results[:30]


def fetch_himalayas(settings: dict[str, Any]) -> list[dict[str, Any]]:
    if not settings.get("search_remote_enabled", True):
        return []
    data = http_get_json("https://himalayas.app/jobs/api?limit=50", timeout=14)
    jobs = data.get("jobs") or []
    results: list[dict[str, Any]] = []
    for item in jobs:
        title = str(item.get("title") or "").strip()
        locs = item.get("locationRestrictions") or []
        if locs:
            joined = " ".join(str(x).lower() for x in locs)
            if not any(ok in joined for ok in ("austria", "europe", "emea", "worldwide", "anywhere", "eu", "dach")):
                continue
        tags = " ".join(str(c) for c in (item.get("categories") or []))
        desc = strip_html(str(item.get("description") or item.get("excerpt") or ""))
        if not _is_relevant_remote_ai(title, tags, desc):
            continue
        url = str(item.get("applicationLink") or item.get("guid") or "").strip()
        if not url:
            continue
        sal = ""
        if item.get("minSalary") or item.get("maxSalary"):
            cur = item.get("currency") or "USD"
            sal = f"{item.get('minSalary') or ''}–{item.get('maxSalary') or ''} {cur}".strip("– ")
        results.append(
            {
                "external_id": make_external_id("himalayas", str(item.get("guid") or url)),
                "source_id": "himalayas",
                "source_name": "Himalayas",
                "title": title,
                "company": str(item.get("companyName") or "").strip(),
                "location": f"Remote ({', '.join(locs[:2])})" if locs else "Remote (Worldwide)",
                "is_remote": True,
                "category_hint": "ai",
                "employment_type": str(item.get("employmentType") or "Remote"),
                "salary_text": sal,
                "url": url,
                "description": desc,
                "published_at": str(item.get("pubDate") or ""),
            }
        )
        if len(results) >= 25:
            break
    return results


def fetch_jobicy(settings: dict[str, Any]) -> list[dict[str, Any]]:
    if not settings.get("search_remote_enabled", True):
        return []
    data = None
    for endpoint in (
        "https://jobicy.com/api/v2/remote-jobs?count=40&geo=europe",
        "https://jobicy.com/api/jobs?count=40&geo=europe",
    ):
        try:
            data = http_get_json(endpoint, timeout=14)
            if data and (data.get("jobs") or isinstance(data, list)):
                break
        except Exception:
            continue
    if not data:
        return []
    jobs = data.get("jobs") if isinstance(data, dict) else data
    results: list[dict[str, Any]] = []
    for item in jobs or []:
        title = html_lib.unescape(str(item.get("jobTitle") or item.get("title") or "").strip())
        tags = str(item.get("jobIndustry") or "")
        desc = strip_html(str(item.get("jobDescription") or item.get("jobExcerpt") or item.get("description") or ""))
        if not _is_relevant_remote_ai(title, tags, desc):
            continue
        url = str(item.get("url") or "").strip()
        if not url:
            continue
        sal = ""
        if item.get("annualSalaryMin") or item.get("annualSalaryMax"):
            sal = f"{item.get('annualSalaryMin') or ''}–{item.get('annualSalaryMax') or ''} {item.get('salaryCurrency') or 'USD'}"
        results.append(
            {
                "external_id": make_external_id("jobicy", str(item.get("id") or url)),
                "source_id": "jobicy",
                "source_name": "Jobicy Europe",
                "title": title,
                "company": html_lib.unescape(str(item.get("companyName") or "").strip()),
                "location": f"Remote ({item.get('jobGeo') or 'Europe'})",
                "is_remote": True,
                "category_hint": "ai",
                "employment_type": str(item.get("jobType") or "Remote"),
                "salary_text": sal,
                "url": url,
                "description": desc,
                "published_at": str(item.get("pubDate") or ""),
            }
        )
        if len(results) >= 25:
            break
    return results


def fetch_remoteok(settings: dict[str, Any]) -> list[dict[str, Any]]:
    if not settings.get("search_remote_enabled", True):
        return []
    data = http_get_json("https://remoteok.com/api", timeout=14)
    if not isinstance(data, list):
        return []
    results: list[dict[str, Any]] = []
    for item in data[1:]:  # Index 0 is legal notice metadata
        if not isinstance(item, dict):
            continue
        title = str(item.get("position") or "").strip()
        loc = str(item.get("location") or "Worldwide").strip()
        if any(us in loc.lower() for us in ("us only", "usa only", "united states only")):
            continue
        tags = " ".join(str(t) for t in (item.get("tags") or []))
        desc = strip_html(str(item.get("description") or ""))
        if not _is_relevant_remote_ai(title, tags, desc):
            continue
        url = str(item.get("url") or item.get("apply_url") or "").strip()
        if not url:
            continue
        sal = ""
        if item.get("salary_min") or item.get("salary_max"):
            sal = f"${item.get('salary_min') or ''}–${item.get('salary_max') or ''}/yr"
        results.append(
            {
                "external_id": make_external_id("remoteok", str(item.get("id") or url)),
                "source_id": "remoteok",
                "source_name": "Remote OK",
                "title": title,
                "company": str(item.get("company") or "").strip(),
                "location": f"Remote ({loc or 'Worldwide'})",
                "is_remote": True,
                "category_hint": "ai",
                "employment_type": "Remote",
                "salary_text": sal,
                "url": url,
                "description": desc,
                "published_at": str(item.get("date") or ""),
            }
        )
        if len(results) >= 20:
            break
    return results


def fetch_weworkremotely(settings: dict[str, Any]) -> list[dict[str, Any]]:
    if not settings.get("search_remote_enabled", True):
        return []
    xml_text = http_get("https://weworkremotely.com/categories/remote-programming-jobs.rss", timeout=14)
    root = ET.fromstring(xml_text)
    results: list[dict[str, Any]] = []
    for item in root.findall(".//item"):
        raw_title = (item.findtext("title") or "").strip()
        company, title = ("", raw_title)
        if ": " in raw_title:
            company, title = raw_title.split(": ", 1)
        desc = strip_html(item.findtext("description") or "")
        link = (item.findtext("link") or "").strip()
        if not link or not _is_relevant_remote_ai(title, "", desc):
            continue
        results.append(
            {
                "external_id": make_external_id("weworkremotely", link),
                "source_id": "weworkremotely",
                "source_name": "We Work Remotely",
                "title": title.strip(),
                "company": company.strip(),
                "location": "Remote (Worldwide)",
                "is_remote": True,
                "category_hint": "ai",
                "employment_type": "Remote",
                "salary_text": "",
                "url": link,
                "description": desc,
                "published_at": (item.findtext("pubDate") or "").strip(),
            }
        )
        if len(results) >= 20:
            break
    return results


# ---------------------------------------------------------------------------
# Optional Official Aggregator APIs (Adzuna AT & Jooble AT)
# ---------------------------------------------------------------------------


def fetch_adzuna_at(settings: dict[str, Any]) -> list[dict[str, Any]]:
    app_id = (settings.get("adzuna_app_id") or "").strip()
    app_key = (settings.get("adzuna_app_key") or "").strip()
    if not app_id or not app_key:
        return []

    queries: list[tuple[str, str]] = []
    if settings.get("search_ai_enabled", True):
        queries.extend([
            ("python ai intern student", "ai"),
            ("machine learning data student", "ai"),
        ])
    if settings.get("search_unskilled_enabled", True):
        queries.extend([
            ("teilzeit reinigung lager", "unskilled"),
            ("abwäscher küchenhilfe hilfskraft", "unskilled"),
            ("bauhelfer aushilfe teilzeit", "unskilled"),
            ("fahrer zusteller nachtschicht teilzeit", "unskilled"),
        ])

    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for what, cat_hint in queries:
        qs = urllib.parse.urlencode(
            {
                "app_id": app_id,
                "app_key": app_key,
                "results_per_page": 20,
                "what": what,
                "where": "Wien",
                "content-type": "application/json",
            }
        )
        url = f"https://api.adzuna.com/v1/api/jobs/at/search/1?{qs}"
        try:
            data = http_get_json(url, timeout=14)
        except Exception:
            continue
        for item in data.get("results") or []:
            jurl = str(item.get("redirect_url") or "").strip()
            if not jurl or jurl in seen:
                continue
            seen.add(jurl)
            loc = (item.get("location") or {}).get("display_name") or "Wien"
            comp = (item.get("company") or {}).get("display_name") or ""
            sal = ""
            if item.get("salary_min") or item.get("salary_max"):
                sal = f"€{int(item.get('salary_min') or 0)}–€{int(item.get('salary_max') or 0)}/Jahr"
            results.append(
                {
                    "external_id": make_external_id("adzuna_at", str(item.get("id") or jurl)),
                    "source_id": "adzuna_at",
                    "source_name": "Adzuna AT",
                    "title": str(item.get("title") or "").strip(),
                    "company": comp,
                    "location": loc,
                    "is_remote": False,
                    "category_hint": cat_hint,
                    "employment_type": str(item.get("contract_time") or ""),
                    "salary_text": sal,
                    "url": jurl,
                    "description": strip_html(str(item.get("description") or "")),
                    "published_at": str(item.get("created") or ""),
                }
            )
    return results


def fetch_jooble_at(settings: dict[str, Any]) -> list[dict[str, Any]]:
    api_key = (settings.get("jooble_api_key") or "").strip()
    if not api_key:
        return []

    queries: list[tuple[str, str]] = []
    if settings.get("search_ai_enabled", True):
        queries.extend([
            ("AI Python Machine Learning Student Intern", "ai"),
            ("Data Science Working Student English", "ai"),
        ])
    if settings.get("search_unskilled_enabled", True):
        queries.extend([
            ("Reinigungskraft Abwäscher Küchenhilfe Teilzeit", "unskilled"),
            ("Lagermitarbeiter Bauhelfer Hilfskraft Teilzeit", "unskilled"),
            ("Fahrer Zusteller Nachtschicht Teilzeit", "unskilled"),
        ])

    endpoint = f"https://jooble.org/api/{urllib.parse.quote(api_key)}"
    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for kw, cat_hint in queries:
        try:
            data = http_post_json(
                endpoint,
                {"keywords": kw, "location": "Wien", "radius": "20", "page": "1", "ResultOnPage": "20"},
                timeout=14,
            )
        except Exception:
            continue
        for item in data.get("jobs") or []:
            jurl = str(item.get("link") or "").strip()
            if not jurl or jurl in seen:
                continue
            seen.add(jurl)
            results.append(
                {
                    "external_id": make_external_id("jooble_at", str(item.get("id") or jurl)),
                    "source_id": "jooble_at",
                    "source_name": f"Jooble ({item.get('source') or 'AT'})",
                    "title": str(item.get("title") or "").strip(),
                    "company": str(item.get("company") or "").strip(),
                    "location": str(item.get("location") or "Wien").strip(),
                    "is_remote": False,
                    "category_hint": cat_hint,
                    "employment_type": str(item.get("type") or ""),
                    "salary_text": str(item.get("salary") or ""),
                    "url": jurl,
                    "description": strip_html(str(item.get("snippet") or "")),
                    "published_at": str(item.get("updated") or ""),
                }
            )
    return results


# ---------------------------------------------------------------------------
# Universal Single-URL & Raw-Text Job Importer
# ---------------------------------------------------------------------------


def import_job_from_url(url: str, db_path=None) -> dict[str, Any]:
    """Fetch any Austrian or international job URL, extract details, evaluate, and save."""
    clean_url = url.strip()
    if not clean_url.startswith(("http://", "https://")):
        raise ValueError("URL должен начинаться с http:// или https://")

    page = http_get(clean_url, timeout=15)
    domain = urllib.parse.urlparse(clean_url).netloc.replace("www.", "")
    ld_jobs = extract_json_ld_jobs(page, "manual_import", f"Импорт ({domain})", clean_url)
    if ld_jobs:
        raw = ld_jobs[0]
        raw["url"] = clean_url
    else:
        title_m = re.search(r"<title[^>]*>(.*?)</title>", page, flags=re.IGNORECASE | re.DOTALL)
        title = strip_html(title_m.group(1)).strip() if title_m else f"Вакансия с {domain}"
        body_text = strip_html(page)[:6000]
        raw = {
            "external_id": make_external_id("manual_import", clean_url),
            "source_id": "manual_import",
            "source_name": f"Импорт ({domain})",
            "title": title[:160],
            "company": domain,
            "location": "Wien",
            "is_remote": False,
            "category_hint": "",
            "employment_type": "",
            "salary_text": "",
            "url": clean_url,
            "description": body_text,
            "published_at": "",
        }

    settings = get_settings(db_path)
    exclusions = list_exclusions(db_path)
    evaluated = evaluate_job(raw, exclusions, settings)
    job_id, _ = upsert_job(evaluated, db_path)
    evaluated["id"] = job_id
    return evaluated


def import_job_from_text(
    title: str,
    company: str,
    location: str,
    description: str,
    url: str = "",
    is_remote: bool = False,
    db_path=None,
) -> dict[str, Any]:
    """Create and evaluate a job directly from pasted text (useful for LinkedIn/AMS login walls)."""
    if not title.strip() and not description.strip():
        raise ValueError("Укажите название вакансии или её текст")
    clean_title = title.strip() or description.strip().splitlines()[0][:120]
    clean_url = url.strip() or f"manual://{hashlib.sha1((clean_title + company).encode()).hexdigest()[:12]}"
    raw = {
        "external_id": make_external_id("manual_text", f"{clean_title}:{company}:{clean_url}"),
        "source_id": "manual_import",
        "source_name": "Ручной импорт",
        "title": clean_title,
        "company": company.strip() or "Работодатель",
        "location": location.strip() or ("Remote" if is_remote else "Wien"),
        "is_remote": is_remote,
        "category_hint": "",
        "employment_type": "",
        "salary_text": "",
        "url": clean_url,
        "description": description.strip(),
        "published_at": "",
    }
    settings = get_settings(db_path)
    exclusions = list_exclusions(db_path)
    evaluated = evaluate_job(raw, exclusions, settings)
    job_id, _ = upsert_job(evaluated, db_path)
    evaluated["id"] = job_id
    return evaluated


# ---------------------------------------------------------------------------
# Full Multi-Source Scan Orchestrator
# ---------------------------------------------------------------------------


def run_full_scan(trigger_type: str = "manual", db_path=None) -> dict[str, Any]:
    """Run all active connectors in parallel, evaluate against rules, and save to SQLite."""
    settings = get_settings(db_path)
    exclusions = list_exclusions(db_path)
    run_id = create_scan_run(trigger_type=trigger_type, db_path=db_path)

    connectors: list[tuple[str, str, Any]] = [
        ("karriere_at", "karriere.at", fetch_karriere_at),
        ("willhaben_jobs", "willhaben.at Jobs", fetch_willhaben_jobs),
        ("indeed_at", "Indeed.at", fetch_indeed_at),
        ("jobs_at", "jobs.at", fetch_jobs_at),
        ("hokify_at", "hokify.at", fetch_hokify_at),
        ("unijobs_at", "unijobs.at", fetch_unijobs_at),
        ("devjobs_at", "devjobs.at", fetch_devjobs_at),
        ("other_at", "AT Метапоиск (jobswien / metajob / standard / studentjob)", fetch_other_at_boards),
        ("arbeitnow", "Arbeitnow (EU/DACH + Remote)", fetch_arbeitnow),
        ("remotive", "Remotive (Remote AI)", fetch_remotive),
        ("himalayas", "Himalayas (Remote AI)", fetch_himalayas),
        ("jobicy", "Jobicy Europe", fetch_jobicy),
        ("remoteok", "Remote OK", fetch_remoteok),
        ("weworkremotely", "We Work Remotely", fetch_weworkremotely),
    ]
    if settings.get("adzuna_app_id") and settings.get("adzuna_app_key"):
        connectors.append(("adzuna_at", "Adzuna Austria API", fetch_adzuna_at))
    if settings.get("jooble_api_key"):
        connectors.append(("jooble_at", "Jooble Austria API", fetch_jooble_at))

    all_raw: list[dict[str, Any]] = []
    source_stats: list[dict[str, Any]] = []

    def _run_one(sid: str, sname: str, fn: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        try:
            items = fn(settings)
            return {"source_id": sid, "name": sname, "status": "ok", "count": len(items), "error": ""}, items
        except urllib.error.HTTPError as e:
            return {"source_id": sid, "name": sname, "status": "blocked", "count": 0, "error": f"HTTP {e.code}"}, []
        except Exception as e:
            return {"source_id": sid, "name": sname, "status": "error", "count": 0, "error": str(e)[:120]}, []

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(_run_one, sid, sname, fn) for sid, sname, fn in connectors]
        for fut in as_completed(futures):
            stat, items = fut.result()
            source_stats.append(stat)
            all_raw.extend(items)

    # Deduplicate by external_id before persisting
    deduped: dict[str, dict[str, Any]] = {}
    for item in all_raw:
        eid = item["external_id"]
        if eid not in deduped or len(item.get("description", "")) > len(deduped[eid].get("description", "")):
            deduped[eid] = item

    new_jobs_list: list[dict[str, Any]] = []
    total_fetched = len(deduped)
    new_count = 0
    matched_count = 0
    excluded_count = 0

    for raw in deduped.values():
        ev = evaluate_job(raw, exclusions, settings)
        job_id, is_new = upsert_job(ev, db_path)
        ev["id"] = job_id
        if is_new:
            new_count += 1
            if not ev["is_excluded"]:
                new_jobs_list.append(ev)
        if ev["is_excluded"]:
            excluded_count += 1
        else:
            matched_count += 1

    source_stats.sort(key=lambda s: (-s["count"], s["name"]))
    finish_scan_run(
        run_id=run_id,
        total_fetched=total_fetched,
        new_jobs=new_count,
        matched_jobs=matched_count,
        excluded_jobs=excluded_count,
        source_stats=source_stats,
        status="completed",
        db_path=db_path,
    )

    new_jobs_list.sort(key=lambda x: -x["match_score"])
    return {
        "run_id": run_id,
        "total_fetched": total_fetched,
        "new_jobs": new_count,
        "matched_jobs": matched_count,
        "excluded_jobs": excluded_count,
        "source_stats": source_stats,
        "top_new_matches": new_jobs_list[:15],
    }
