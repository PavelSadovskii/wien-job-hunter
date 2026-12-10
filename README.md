# Wien Job Hunter 🚇🤖

**Automated Vienna & Remote AI Job Aggregator, Transit Commute Filter, and Tailored CV / Cover Letter Studio**

Built with zero external dependencies (pure Python 3 + SQLite + HTML/CSS/JS) for international students in Vienna looking for part-time (≤ 20h/week) AI/ML internships, working-student positions, or entry-level local jobs.

---

## Key Features
- **Multi-Source Job Ingestion**: Concurrently fetches listings from major Austrian portals (`karriere.at`, `willhaben.at`, `jobs.at`, `hokify.at`, `unijobs.at`, `devjobs.at`, `metajob.at`, `derStandard`, `StudentJob.at`), open remote AI/tech feeds (`Arbeitnow`, `Remotive`, `Himalayas`, `Jobicy`, `Remote OK`, `We Work Remotely`), plus optional `Adzuna AT` & `Jooble AT` aggregators and a universal URL/text job importer.
- **Vienna Public Transit Commute Estimator**: Estimates door-to-door transit time from a configurable Vienna U-Bahn station (default: **U2 Lina-Loos-Platz, 1220 Wien**) across all 23 Viennese districts (`1010–1230`), key landmarks, and commuter-belt towns, with one-click Google Maps transit links.
- **Customizable Exclusion & Scoring Engine**: Pre-loaded with Austrian labor-market & language blockers (e.g., *freier Zugang zum österreichischen Arbeitsmarkt*, *Deutsch B2/C1*, retail/cashier roles, full-time-only postings) plus live rule editing and instant re-evaluation of all stored jobs.
- **GitHub Portfolio Importer**: Pulls your repositories, tech stack, and README summaries directly from GitHub into your candidate profile.
- **AI CV (A4 PDF) & Cover Letter Studio**: Uses **Gemini 3.5 Flash-Lite / 3.8 Flash** (with an offline template fallback) to generate tailored DACH-format *Lebenslauf* (clean A4 print-to-PDF) and cover letters in natural English or simple German (A2/B1), including an optional AMS 20h/week student permit note (*ohne Arbeitsmarktprüfung*).
- **Daily Morning Automation**: macOS `launchd` scheduler + native macOS desktop notifications + **Telegram Bot morning digest**.

---

## Quick Start / Быстрый запуск

```bash
cd wien-job-hunter
python3 server.py
```
Или просто дважды кликни по `start.command` на macOS — браузер откроет `http://127.0.0.1:8765`.

### Настройка (в интерфейсе во вкладке «⚙️ Настройки»)
1. **Gemini API Key** (бесплатный ключ на [Google AI Studio](https://aistudio.google.com/apikey)) — для ИИ-генерации резюме и писем. Без ключа работает встроенный шаблонный генератор.
2. **GitHub Import** — укажи свой логин GitHub во вкладке **«👤 Мой профиль»**, чтобы автоматически подтянуть проекты и стек в резюме.
3. **Telegram-бот** — создай бота у `@BotFather`, напиши ему `/start`, узнай `Chat ID` через `@userinfobot` и проверь отправку кнопкой в Настройках.
4. **Ежедневный утренний автосбор (macOS)** — включи в Настройках или выполни:
   ```bash
   ./install_schedule.sh 7 30
   ```
   Отключить: `./install_schedule.sh --remove`

## Architecture
```text
wien-job-hunter/
├── server.py               # ThreadingHTTPServer REST API + static UI
├── daily_scan.py           # Scheduled morning scanner CLI
├── install_schedule.sh     # macOS LaunchAgent installer
├── backend/
│   ├── db.py               # SQLite schema & CRUD
│   ├── commute.py          # Vienna U2 transit commute model
│   ├── filters.py          # Exclusion rules, metadata extraction & scoring
│   ├── sources.py          # Multi-threaded Austrian + remote connectors
│   ├── github_import.py    # GitHub portfolio & skills importer
│   ├── ai_engine.py        # Gemini 3.5 Flash-Lite / 3.8 Flash CV studio + fallback
│   └── notifier.py         # Telegram Bot digest & macOS notifications
├── static/                 # Vanilla HTML/CSS/JS dashboard + A4 print stylesheet
└── tests/
    └── test_core.py        # Unit & integration test suite
```

## Running Tests
```bash
QUIET_SERVER=1 python3 tests/test_core.py
```

> **Privacy**: Local database (`data/jobs.db`), API keys, profile photo, and scan logs are excluded via `.gitignore` and never committed.
