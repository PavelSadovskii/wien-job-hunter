"""Import projects and technical skills from a GitHub account for CV building."""

from __future__ import annotations

import json
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

try:
    import certifi

    SSL_CONTEXT = ssl.create_default_context(cafile=certifi.where())
except Exception:
    SSL_CONTEXT = ssl.create_default_context()


def extract_github_username(raw_input: str) -> str:
    val = (raw_input or "").strip().rstrip("/")
    if not val:
        return ""
    if "github.com/" in val.lower():
        parsed = urllib.parse.urlparse(val if val.startswith("http") else f"https://{val}")
        parts = [p for p in parsed.path.split("/") if p]
        return parts[0] if parts else ""
    return val.lstrip("@")


def _gh_get(url: str, token: str = "", timeout: int = 14) -> Any:
    headers = {
        "User-Agent": "WienJobHunter/1.0",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token.strip():
        headers["Authorization"] = f"Bearer {token.strip()}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CONTEXT) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _fetch_readme_snippet(owner: str, repo: str, token: str = "") -> str:
    """Fetch first meaningful sentence from README if repository description is empty."""
    url = f"https://api.github.com/repos/{urllib.parse.quote(owner)}/{urllib.parse.quote(repo)}/readme"
    try:
        headers = {
            "User-Agent": "WienJobHunter/1.0",
            "Accept": "application/vnd.github.raw+json",
        }
        if token.strip():
            headers["Authorization"] = f"Bearer {token.strip()}"
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=6, context=SSL_CONTEXT) as resp:
            text = resp.read(2500).decode("utf-8", errors="replace")
        for line in text.splitlines():
            clean = re.sub(r"[#>*`\[\]]+", "", line).strip()
            clean = re.sub(r"\(https?://[^)]+\)", "", clean).strip()
            if len(clean) >= 24 and not clean.lower().startswith(("http", "![", "<img", "license")):
                return clean[:160]
    except Exception:
        pass
    return ""


def parse_github_repos(repos: list[dict[str, Any]], include_forks: bool = False, max_projects: int = 8) -> dict[str, Any]:
    """Pure transformation from GitHub API repo list into CV-ready projects and skills."""
    filtered: list[dict[str, Any]] = []
    for r in repos:
        if not isinstance(r, dict):
            continue
        if r.get("archived"):
            continue
        if r.get("fork") and not include_forks:
            continue
        filtered.append(r)

    # Sort by stars desc, then pushed_at desc
    filtered.sort(
        key=lambda r: (
            int(r.get("stargazers_count") or 0),
            str(r.get("pushed_at") or r.get("updated_at") or ""),
        ),
        reverse=True,
    )

    languages: list[str] = []
    seen_langs: set[str] = set()
    projects: list[dict[str, Any]] = []
    project_lines: list[str] = []

    for r in filtered:
        lang = (r.get("language") or "").strip()
        if lang and lang.lower() not in seen_langs:
            seen_langs.add(lang.lower())
            languages.append(lang)
        for topic in (r.get("topics") or [])[:5]:
            t_clean = str(topic).strip()
            if t_clean and t_clean.lower() not in seen_langs and len(languages) < 18:
                seen_langs.add(t_clean.lower())
                languages.append(t_clean)

    for r in filtered[:max_projects]:
        name = str(r.get("name") or "").strip()
        desc = str(r.get("description") or "").strip()
        lang = str(r.get("language") or "").strip()
        topics = [str(t).strip() for t in (r.get("topics") or [])[:4] if str(t).strip()]
        html_url = str(r.get("html_url") or "").strip()
        stars = int(r.get("stargazers_count") or 0)
        is_private = bool(r.get("private"))

        stack_parts = [p for p in ([lang] + topics) if p]
        stack_str = ", ".join(dict.fromkeys(stack_parts))
        summary = desc or (f"Software project built with {stack_str}" if stack_str else "Personal software project")
        bullet = f"{name}"
        if stack_str:
            bullet += f" ({stack_str})"
        bullet += f" — {summary}"
        if html_url and not is_private:
            bullet += f" [{html_url}]"

        projects.append(
            {
                "name": name,
                "description": summary,
                "language": lang,
                "topics": topics,
                "stars": stars,
                "private": is_private,
                "url": html_url,
                "bullet": bullet,
            }
        )
        project_lines.append(bullet)

    return {
        "projects": projects,
        "projects_text": "\n".join(project_lines),
        "skills": languages,
        "skills_text": ", ".join(languages),
        "total_repos_scanned": len(repos),
        "selected_count": len(projects),
    }


def fetch_github_portfolio(
    username_or_url: str,
    token: str = "",
    include_forks: bool = False,
    max_projects: int = 8,
) -> dict[str, Any]:
    """Fetch public (or private with PAT) repos from GitHub and format them for CV profile."""
    username = extract_github_username(username_or_url)
    tok = (token or "").strip()

    if not username and not tok:
        raise ValueError("Укажи логин GitHub (или ссылку https://github.com/username)")

    try:
        if tok:
            # Authenticated user endpoint returns both public & private repos owned by user
            user_info = _gh_get("https://api.github.com/user", token=tok)
            if not username:
                username = str(user_info.get("login") or "")
            repos = _gh_get(
                "https://api.github.com/user/repos?per_page=50&sort=updated&affiliation=owner",
                token=tok,
            )
        else:
            user_info = _gh_get(f"https://api.github.com/users/{urllib.parse.quote(username)}")
            repos = _gh_get(
                f"https://api.github.com/users/{urllib.parse.quote(username)}/repos?per_page=50&sort=updated&type=owner"
            )
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise ValueError(f"Пользователь GitHub «{username}» не найден") from e
        if e.code == 401:
            raise ValueError("Неверный GitHub Token (401 Unauthorized)") from e
        if e.code == 403:
            raise ValueError("Лимит запросов GitHub API исчерпан — попробуй через пару минут или укажи токен") from e
        raise RuntimeError(f"GitHub API HTTP {e.code}: {e.reason}") from e

    # Fill missing descriptions from README for top 5 repos
    non_forks = [r for r in repos if isinstance(r, dict) and not r.get("archived") and (include_forks or not r.get("fork"))]
    filled = 0
    for r in non_forks[:8]:
        if not (r.get("description") or "").strip() and filled < 4:
            owner_login = (r.get("owner") or {}).get("login") or username
            snippet = _fetch_readme_snippet(owner_login, str(r.get("name") or ""), token=tok)
            if snippet:
                r["description"] = snippet
                filled += 1

    parsed = parse_github_repos(repos, include_forks=include_forks, max_projects=max_projects)
    parsed["username"] = username
    parsed["github_url"] = f"https://github.com/{username}" if username else ""
    parsed["profile_name"] = str(user_info.get("name") or "")
    parsed["bio"] = str(user_info.get("bio") or "")
    return parsed
