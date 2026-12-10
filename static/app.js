/* Wien Job Hunter — Frontend Application */

const state = {
  settings: {},
  profile: {},
  stats: {},
  jobs: [],
  exclusions: [],
  sourcesCatalog: [],
  lastSourceStats: [],
  currentJob: null,
  currentApp: null,
  scanPollTimer: null,
  searchDebounce: null,
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function showToast(msg, ms = 3000) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(el._timer);
  el._timer = setTimeout(() => el.classList.add("hidden"), ms);
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.error || `HTTP ${res.status}`);
  }
  return data;
}

/* ---------------- Initialization ---------------- */

async function init() {
  bindEvents();
  await loadDashboard();
  await Promise.all([loadJobs(), loadExclusions(), loadSources()]);

  if (!state.profile.completed) {
    openOnboarding();
  }
}

async function loadDashboard() {
  const data = await api("/api/dashboard");
  state.stats = data.stats || {};
  state.settings = data.settings || {};
  state.profile = data.profile || {};

  renderStats();
  populateProfileForm();
  populateSettingsForm(data.scheduler);

  const mc = state.settings.max_commute_min || 60;
  $("#hdr-max-commute").textContent = mc;
  $("#f-commute").value = mc;
  $("#f-commute-val").textContent = `${mc} мин`;

  if (data.scan && data.scan.running) {
    setScanningUI(true);
    startScanPolling();
  }
}

function renderStats() {
  const s = state.stats;
  $("#stat-today").textContent = s.today_new ?? 0;
  $("#stat-matched").textContent = s.matched ?? 0;
  $("#stat-ai").textContent = s.ai_count ?? 0;
  $("#stat-unskilled").textContent = s.unskilled_count ?? 0;
  $("#stat-excluded").textContent = s.excluded ?? 0;
  $("#stat-applied").textContent = s.applied ?? 0;
}

/* ---------------- Jobs Feed ---------------- */

function getFilterQueryString() {
  const params = new URLSearchParams();
  const q = $("#f-query").value.trim();
  if (q) params.set("q", q);
  params.set("category", $("#f-category").value);
  params.set("remote_mode", $("#f-remote").value);
  params.set("language", $("#f-language").value);
  const hrs = $("#f-hours").value;
  if (hrs) params.set("max_hours", hrs);
  params.set("status", $("#f-status").value);
  params.set("sort", $("#f-sort").value);
  params.set("max_commute", $("#f-commute").value);
  if ($("#f-only-today").checked) params.set("only_today", "1");
  if ($("#f-show-excluded").checked) params.set("show_excluded", "1");
  return params.toString();
}

async function loadJobs() {
  const qs = getFilterQueryString();
  const data = await api(`/api/jobs?${qs}`);
  state.jobs = data.jobs || [];
  $("#jobs-count").textContent = `Показано: ${state.jobs.length}`;
  renderJobsList();
}

function renderJobsList() {
  const root = $("#jobs-list");
  if (!state.jobs.length) {
    root.innerHTML = `
      <div class="empty-state">
        <h3>Пока нет вакансий по выбранным фильтрам</h3>
        <p>Нажми <strong>«🔄 Обновить вакансии»</strong> сверху, чтобы собрать свежие предложения по Вене и Remote AI, либо ослабь фильтры.</p>
      </div>`;
    return;
  }

  root.innerHTML = state.jobs
    .map((job) => {
      const scoreClass = job.match_score >= 70 ? "" : job.match_score >= 45 ? "mid" : "low";
      const catChip =
        job.category === "ai"
          ? `<span class="chip chip-ai">🤖 ИИ / IT</span>`
          : `<span class="chip chip-unskilled">🧰 Без опыта</span>`;

      const commuteChip = job.is_remote
        ? `<span class="chip chip-remote">🌍 Remote</span>`
        : job.commute_minutes != null
        ? `<span class="chip chip-commute" title="${esc(job.commute_note)}">🚇 ~${job.commute_minutes} мин · ${esc(job.district || "Wien")}</span>`
        : `<span class="chip chip-neutral">📍 ${esc(job.location || "Wien")}</span>`;

      const hoursChip = job.hours_per_week
        ? `<span class="chip ${job.hours_per_week <= 20 ? "chip-good" : "chip-warn"}">⏱ ~${job.hours_per_week} ч/нед</span>`
        : "";
      const salChip = job.salary_text ? `<span class="chip chip-neutral">💶 ${esc(job.salary_text)}</span>` : "";
      const langChip = `<span class="chip chip-neutral">${job.language_detected === "en" ? "🇬🇧 EN" : "🇦🇹 DE"} · Немецкий: ${esc(job.german_required || "—")}</span>`;

      const posTags = (job.positive_tags || [])
        .slice(0, 4)
        .map((t) => `<span class="chip chip-good">${esc(t)}</span>`)
        .join("");

      const warnTags = (job.warning_reasons || [])
        .slice(0, 2)
        .map((w) => `<span class="chip chip-warn">⚠️ ${esc(w)}</span>`)
        .join("");

      const exTags = (job.exclude_reasons || [])
        .slice(0, 2)
        .map((e) => `<span class="chip chip-bad">🚫 ${esc(e)}</span>`)
        .join("");

      const appBadge = job.has_application ? `<span class="chip chip-good">📄 Резюме готово</span>` : "";
      const emailBadge = job.apply_email ? `<span class="chip chip-good" title="Найдена почта: ${esc(job.apply_email)}">✉️ Авто-отклик Email</span>` : "";
      const statusLabels = { new: "", saved: "⭐", applied: "📨 Отклик", interview: "🎯 Интервью", rejected: "❌ Отказ" };
      const stBadge = statusLabels[job.status] ? `<span class="chip chip-neutral">${statusLabels[job.status]}</span>` : "";

      return `
      <article class="job-card ${job.is_excluded ? "is-excluded" : ""}" data-job-id="${job.id}">
        <div class="job-card-top">
          <div>
            <h3 class="job-title" data-open-job="${job.id}">${esc(job.title)}</h3>
            <div class="job-company">${esc(job.company || "Работодатель")}</div>
          </div>
          <span class="score-badge ${scoreClass}" title="Оценка соответствия твоему профилю">${job.match_score}%</span>
        </div>

        <div class="meta-chips">
          ${catChip}
          ${commuteChip}
          ${hoursChip}
          ${salChip}
          ${langChip}
          ${emailBadge}
          ${appBadge}
          ${stBadge}
        </div>

        <p class="job-summary">${esc(job.summary || job.description || "")}</p>

        <div class="tags-wrap">
          ${exTags}
          ${warnTags}
          ${posTags}
        </div>

        <div class="job-card-footer">
          <span class="job-source-label">${esc(job.source_name)}</span>
          <div class="job-footer-btns">
            ${
              job.commute_route_url
                ? `<a class="btn btn-ghost btn-sm" href="${esc(job.commute_route_url)}" target="_blank" rel="noopener" title="Открыть маршрут в Google Maps">🗺 Маршрут</a>`
                : ""
            }
            <button class="btn btn-primary btn-sm" data-open-job="${job.id}">📄 Открыть и резюме</button>
          </div>
        </div>
      </article>`;
    })
    .join("");
}

/* ---------------- Job Modal + CV/Cover Letter Studio ---------------- */

async function openJobModal(jobId) {
  const data = await api(`/api/jobs/${jobId}`);
  const job = data.job;
  state.currentJob = job;

  $("#mj-title").textContent = job.title;
  const commuteStr = job.is_remote
    ? "🌍 Удалённо"
    : job.commute_minutes != null
    ? `🚇 ~${job.commute_minutes} мин от U2 Lina-Loos-Platz (${job.commute_note})`
    : `📍 ${job.location}`;

  $("#mj-meta").innerHTML = `
    <span><strong>${esc(job.company)}</strong></span>
    <span>${esc(commuteStr)}</span>
    ${job.salary_text ? `<span>💶 ${esc(job.salary_text)}</span>` : ""}
    <span>Источник: ${esc(job.source_name)}</span>
  `;

  $("#mj-original-link").href = job.url.startsWith("http") ? job.url : "#";
  $("#mj-original-link").classList.toggle("hidden", !job.url.startsWith("http"));

  const routeBtn = $("#mj-route-link");
  if (job.commute_route_url) {
    routeBtn.href = job.commute_route_url;
    routeBtn.classList.remove("hidden");
  } else {
    routeBtn.classList.add("hidden");
  }

  $("#mj-status").value = job.status || "new";
  $("#mj-notes").value = job.notes || "";
  $("#mj-description").textContent = job.description || "Описание отсутствует.";

  const alertsHtml = [
    ...(job.exclude_reasons || []).map((r) => `<div class="alert-box bad">🚫 Исключено правилом: ${esc(r)}</div>`),
    ...(job.warning_reasons || []).map((r) => `<div class="alert-box warn">⚠️ Внимание: ${esc(r)}</div>`),
  ].join("");
  $("#mj-alerts").innerHTML = alertsHtml;

  $("#mj-tags").innerHTML = (job.positive_tags || [])
    .map((t) => `<span class="chip chip-good">${esc(t)}</span>`)
    .join("");

  // Studio controls defaults
  $("#st-lang").value = state.settings.default_cv_language || "auto";
  $("#st-ams").checked = state.settings.include_ams_note_default !== false;

  // Load previously generated application if present
  const existingApps = job.applications || [];
  if (existingApps.length > 0) {
    renderApplication(existingApps[0]);
  } else {
    state.currentApp = null;
    $("#studio-result").classList.add("hidden");
    $("#studio-empty").classList.remove("hidden");
  }

  $("#modal-job").classList.remove("hidden");
}

function renderApplication(app, defaultSubject = "") {
  state.currentApp = app;
  $("#studio-empty").classList.add("hidden");
  $("#studio-loading").classList.add("hidden");
  $("#studio-result").classList.remove("hidden");

  const langMap = { en: "English", de_a2: "Deutsch A2", de_b1: "Deutsch B1" };
  const genLabel = app.generated_by.startsWith("gemini")
    ? `✨ Gemini (${app.generated_by.replace("gemini:", "")}) · ${langMap[app.language] || app.language}`
    : `⚡ Умный шаблон · ${langMap[app.language] || app.language}`;
  $("#st-generated-by").textContent = genLabel;

  const tipsEl = $("#st-tips");
  if (app.tips) {
    tipsEl.textContent = `💡 Совет: ${app.tips}`;
    tipsEl.classList.remove("hidden");
  } else {
    tipsEl.classList.add("hidden");
  }

  $("#st-cover-letter").value = app.cover_letter || "";
  renderCVPreview(app.cv_json || {});

  // Setup Apply Box
  const job = state.currentJob || {};
  $("#btn-download-pdf").href = `/api/jobs/${job.id}/cv.pdf`;
  $("#ap-email").value = job.apply_email || "";
  const fullName = state.profile.full_name || "";
  const fallbackSubj =
    app.language === "en"
      ? `Application: ${job.title || ""}${fullName ? " — " + fullName : ""}`
      : `Bewerbung als ${job.title || ""}${fullName ? " — " + fullName : ""}`;
  $("#ap-subject").value = defaultSubject || fallbackSubj;
  $("#ap-status").textContent = "";

  const histEl = $("#st-sent-history");
  const hist = job.sent_history || [];
  if (hist.length) {
    const last = hist[0];
    histEl.textContent = `✅ Уже отправлено (${(last.sent_at || "").slice(0, 16).replace("T", " ")}) → ${last.recipient}`;
    histEl.classList.remove("hidden");
  } else {
    histEl.classList.add("hidden");
  }
}

function renderCVPreview(cv) {
  const isEn = state.currentApp && state.currentApp.language === "en";
  const labels = isEn
    ? {
        summary: "Profile",
        skills: "Key Skills",
        education: "Education",
        projects: "Projects",
        experience: "Experience",
        languages: "Languages",
        availability: "Availability & Work Permit",
      }
    : {
        summary: "Kurzprofil",
        skills: "Kompetenzen & Stärken",
        education: "Ausbildung",
        projects: "Projekte",
        experience: "Praxiserfahrung",
        languages: "Sprachkenntnisse",
        availability: "Verfügbarkeit & Aufenthaltstitel",
      };

  const contactItems = [
    cv.address ? `📍 ${esc(cv.address)}` : "",
    cv.phone ? `📞 ${esc(cv.phone)}` : "",
    cv.email ? `✉️ ${esc(cv.email)}` : "",
    cv.birth_date ? `🎂 ${esc(cv.birth_date)}` : "",
    cv.nationality ? `🌐 ${esc(cv.nationality)}` : "",
    cv.github_url ? `GitHub: ${esc(cv.github_url)}` : "",
    cv.linkedin_url ? `LinkedIn: ${esc(cv.linkedin_url)}` : "",
  ].filter(Boolean);

  const eduHtml = (cv.education || [])
    .map(
      (e) => `
      <div style="margin-bottom:6px;">
        <strong>${esc(e.institution || "")}</strong> <span style="color:#64748b;">(${esc(e.period || "")})</span><br/>
        <span>${esc(e.details || "")}</span>
      </div>`
    )
    .join("");

  const skillsHtml = (cv.skills || [])
    .map((s) => `<span class="cv-skill-tag">${esc(s)}</span>`)
    .join("");

  const projectsHtml = (cv.projects || []).length
    ? `<div class="cv-sec"><h4 class="cv-sec-title">${labels.projects}</h4><ul class="cv-list">${cv.projects
        .map((p) => `<li>${esc(p)}</li>`)
        .join("")}</ul></div>`
    : "";

  const expHtml = (cv.experience || []).length
    ? `<div class="cv-sec"><h4 class="cv-sec-title">${labels.experience}</h4><ul class="cv-list">${cv.experience
        .map((p) => `<li>${esc(p)}</li>`)
        .join("")}</ul></div>`
    : "";

  const langsHtml = (cv.languages || [])
    .map((l) => `<div><strong>${esc(l.name)}:</strong> ${esc(l.level)}</div>`)
    .join("");

  const html = `
    <div class="cv-header">
      <div>
        <h2 class="cv-name">${esc(cv.full_name || "Vorname Nachname")}</h2>
        <div class="cv-headline">${esc(cv.headline || "")}</div>
        <div class="cv-contact">${contactItems.map((c) => `<span>${c}</span>`).join("")}</div>
      </div>
      ${cv.photo_data_url ? `<img class="cv-photo" src="${esc(cv.photo_data_url)}" alt="Photo" />` : ""}
    </div>

    ${cv.summary ? `<div class="cv-sec"><h4 class="cv-sec-title">${labels.summary}</h4><div>${esc(cv.summary)}</div></div>` : ""}

    <div class="cv-sec">
      <h4 class="cv-sec-title">${labels.education}</h4>
      ${eduHtml}
    </div>

    <div class="cv-sec">
      <h4 class="cv-sec-title">${labels.skills}</h4>
      <div class="cv-skills-list">${skillsHtml}</div>
    </div>

    ${projectsHtml}
    ${expHtml}

    <div class="cv-sec">
      <h4 class="cv-sec-title">${labels.languages}</h4>
      <div class="cv-lang-grid">${langsHtml}</div>
    </div>

    <div class="cv-sec">
      <h4 class="cv-sec-title">${labels.availability}</h4>
      <div>${esc(cv.availability || "")}</div>
      ${cv.work_permit ? `<div class="cv-permit-box" style="margin-top:6px;">${esc(cv.work_permit)}</div>` : ""}
    </div>
  `;

  $("#cv-preview-sheet").innerHTML = html;
}

function buildPlainCVText(cv) {
  const lines = [
    cv.full_name || "",
    cv.headline || "",
    [cv.address, cv.phone, cv.email, cv.github_url].filter(Boolean).join(" | "),
    "",
    "PROFILE:",
    cv.summary || "",
    "",
    "EDUCATION:",
    ...(cv.education || []).map((e) => `- ${e.institution} (${e.period}): ${e.details}`),
    "",
    "SKILLS:",
    (cv.skills || []).join(", "),
  ];
  if ((cv.projects || []).length) {
    lines.push("", "PROJECTS:", ...cv.projects.map((p) => `- ${p}`));
  }
  if ((cv.experience || []).length) {
    lines.push("", "EXPERIENCE:", ...cv.experience.map((p) => `- ${p}`));
  }
  lines.push(
    "",
    "LANGUAGES:",
    ...(cv.languages || []).map((l) => `- ${l.name}: ${l.level}`),
    "",
    "AVAILABILITY:",
    cv.availability || ""
  );
  if (cv.work_permit) lines.push("", cv.work_permit);
  return lines.join("\n").trim();
}

async function generateCurrentApplication() {
  if (!state.currentJob) return;
  $("#studio-empty").classList.add("hidden");
  $("#studio-result").classList.add("hidden");
  $("#studio-loading").classList.remove("hidden");

  try {
    const res = await api(`/api/jobs/${state.currentJob.id}/generate`, {
      method: "POST",
      body: JSON.stringify({
        language: $("#st-lang").value,
        include_ams_note: $("#st-ams").checked,
      }),
    });
    renderApplication(res.application, res.default_subject || "");
    showToast("Резюме и сопроводительное письмо готовы!");
    loadJobs();
  } catch (err) {
    $("#studio-loading").classList.add("hidden");
    $("#studio-empty").classList.remove("hidden");
    showToast(`Ошибка генерации: ${err.message}`, 4500);
  }
}

/* ---------------- Exclusions Manager ---------------- */

async function loadExclusions() {
  const data = await api("/api/exclusions");
  state.exclusions = data.exclusions || [];
  $("#pill-exclusions").textContent = state.exclusions.filter((r) => r.enabled).length;
  renderExclusions();
}

function renderExclusions() {
  const catNames = {
    permit: "Разрешение / AMS",
    language: "Немецкий",
    role: "Профессия",
    hours: "Часы / Vollzeit",
    custom: "Своё правило",
  };
  $("#exclusions-list").innerHTML = state.exclusions
    .map(
      (r) => `
    <div class="ex-row ${r.enabled ? "" : "disabled"}" data-rule-id="${r.id}">
      <input type="checkbox" class="ex-toggle" ${r.enabled ? "checked" : ""} title="Включить / выключить" />
      <span class="ex-phrase">${esc(r.phrase)}</span>
      <span class="chip chip-neutral">${esc(catNames[r.category] || r.category)}</span>
      <select class="select select-sm ex-mode-select">
        <option value="exclude" ${r.mode === "exclude" ? "selected" : ""}>🚫 Исключать</option>
        <option value="warn" ${r.mode === "warn" ? "selected" : ""}>⚠️ Предупреждать</option>
      </select>
      <span class="muted small">${esc(r.note || "")}</span>
      <button class="btn btn-danger btn-sm ex-delete" title="Удалить">✕</button>
    </div>`
    )
    .join("");
}

/* ---------------- Top-30 Sources Catalog ---------------- */

async function loadSources() {
  const data = await api("/api/sources");
  state.sourcesCatalog = data.catalog || [];
  state.lastSourceStats = data.last_stats || [];
  renderSources();
}

function renderSources() {
  const healthEl = $("#last-scan-health");
  if (state.lastSourceStats.length) {
    healthEl.innerHTML = state.lastSourceStats
      .map((s) => {
        const cls = s.count > 0 ? "chip-good" : s.status === "ok" ? "chip-neutral" : "chip-warn";
        const extra = s.error ? ` (${s.error})` : "";
        return `<span class="chip ${cls}">${esc(s.name)}: <strong>${s.count}</strong>${esc(extra)}</span>`;
      })
      .join("");
  } else {
    healthEl.innerHTML = `<span class="chip chip-neutral">Сбор ещё не запускался — нажми «🔄 Обновить вакансии» сверху</span>`;
  }

  const modeBadge = {
    auto: `<span class="chip chip-good">Автосбор</span>`,
    api_key: `<span class="chip chip-ai">Бесплатный API-ключ</span>`,
    quick_link: `<span class="chip chip-neutral">Быстрый поиск + Импорт</span>`,
  };

  $("#sources-grid").innerHTML = state.sourcesCatalog
    .map(
      (s) => `
    <div class="source-card">
      <div class="source-card-head">
        <span class="source-name">${esc(s.name)}</span>
        ${modeBadge[s.mode] || ""}
      </div>
      <div class="muted small">${esc(s.region)} · ${esc(s.focus)}</div>
      <div class="source-links">
        <a class="btn btn-secondary btn-sm" href="${esc(s.url_ai)}" target="_blank" rel="noopener">🤖 ИИ / IT</a>
        <a class="btn btn-secondary btn-sm" href="${esc(s.url_unskilled)}" target="_blank" rel="noopener">🧰 Без опыта</a>
      </div>
    </div>`
    )
    .join("");
}

/* ---------------- Profile & Settings Forms ---------------- */

function populateProfileForm() {
  const form = $("#form-profile");
  const p = state.profile;
  for (const field of form.elements) {
    if (field.name && p[field.name] !== undefined) {
      field.value = p[field.name] ?? "";
    }
  }
  const preview = $("#profile-photo-preview");
  if (p.photo_data_url) {
    preview.src = p.photo_data_url;
    preview.classList.remove("hidden");
  } else {
    preview.classList.add("hidden");
  }
}

function populateSettingsForm(scheduler) {
  const form = $("#form-settings");
  const s = state.settings;
  for (const field of form.elements) {
    if (!field.name || s[field.name] === undefined) continue;
    if (field.type === "checkbox") {
      field.checked = Boolean(s[field.name]);
    } else {
      field.value = s[field.name] ?? "";
    }
  }
  $("#sched-time").value = s.daily_scan_time || "07:30";
  if (scheduler) {
    $("#sched-status-label").textContent = scheduler.installed
      ? `✅ Включён (ежедневно в ${s.daily_scan_time || "07:30"})`
      : "⏸ Выключен";
  }
}

function openOnboarding() {
  const form = $("#form-onboarding");
  const p = state.profile;
  form.elements.full_name.value = p.full_name || "";
  form.elements.email.value = p.email || "";
  form.elements.phone.value = p.phone || "";
  form.elements.address.value = p.address || "1220 Wien (nähe U2 Lina-Loos-Platz)";
  form.elements.ai_skills.value = p.ai_skills || "";
  form.elements.projects.value = p.projects || "";
  $("#modal-onboarding").classList.remove("hidden");
}

/* ---------------- Live Scanning ---------------- */

function setScanningUI(running) {
  $("#btn-scan").disabled = running;
  $("#btn-scan-label").textContent = running ? "Идёт сбор..." : "Обновить вакансии";
  $("#scan-banner").classList.toggle("hidden", !running);
}

async function triggerScan() {
  try {
    setScanningUI(true);
    $("#scan-banner-text").textContent = "Сканируем австрийские и remote-сайты вакансий (обычно 15–35 сек)...";
    await api("/api/scan/start", { method: "POST", body: JSON.stringify({ notify: false }) });
    startScanPolling();
  } catch (err) {
    setScanningUI(false);
    showToast(`Ошибка запуска сканирования: ${err.message}`, 4000);
  }
}

function startScanPolling() {
  clearInterval(state.scanPollTimer);
  state.scanPollTimer = setInterval(async () => {
    try {
      const res = await api("/api/scan/status");
      state.stats = res.stats || state.stats;
      renderStats();
      if (!res.scan.running) {
        clearInterval(state.scanPollTimer);
        setScanningUI(false);
        const lr = res.scan.last_result;
        if (lr) {
          showToast(`Готово! Найдено ${lr.total_fetched} (новых: ${lr.new_jobs}, подходящих: ${lr.matched_jobs})`, 5000);
        } else if (res.scan.last_error) {
          showToast(`Ошибка сбора: ${res.scan.last_error}`, 5000);
        }
        await Promise.all([loadJobs(), loadSources()]);
      }
    } catch {
      clearInterval(state.scanPollTimer);
      setScanningUI(false);
    }
  }, 2200);
}

/* ---------------- Event Binding ---------------- */

function bindEvents() {
  // Navigation tabs
  $$(".tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      $$(".tab").forEach((b) => b.classList.remove("active"));
      $$(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      $(`#tab-${btn.dataset.tab}`).classList.add("active");
    });
  });

  // Quick stat filters
  $$(".stat-card").forEach((card) => {
    card.addEventListener("click", () => {
      // Switch to jobs tab
      $$(".tab").forEach((b) => b.classList.remove("active"));
      $$(".tab-panel").forEach((p) => p.classList.remove("active"));
      $('[data-tab="jobs"]').classList.add("active");
      $("#tab-jobs").classList.add("active");

      const mode = card.dataset.quickFilter;
      resetFilters(false);
      if (mode === "today") $("#f-only-today").checked = true;
      if (mode === "ai") $("#f-category").value = "ai";
      if (mode === "unskilled") $("#f-category").value = "unskilled";
      if (mode === "excluded") $("#f-show-excluded").checked = true;
      if (mode === "applied") $("#f-status").value = "applied";
      loadJobs();
    });
  });

  // Filter controls
  $("#f-query").addEventListener("input", () => {
    clearTimeout(state.searchDebounce);
    state.searchDebounce = setTimeout(loadJobs, 220);
  });
  ["#f-category", "#f-remote", "#f-language", "#f-hours", "#f-status", "#f-sort", "#f-only-today", "#f-show-excluded"].forEach(
    (sel) => $(sel).addEventListener("change", loadJobs)
  );
  $("#f-commute").addEventListener("input", (e) => {
    $("#f-commute-val").textContent = `${e.target.value} мин`;
  });
  $("#f-commute").addEventListener("change", loadJobs);
  $("#btn-reset-filters").addEventListener("click", () => resetFilters(true));

  // Scan button
  $("#btn-scan").addEventListener("click", triggerScan);

  // Open job detail modal
  $("#jobs-list").addEventListener("click", (e) => {
    const target = e.target.closest("[data-open-job]");
    if (target) {
      openJobModal(Number(target.dataset.openJob));
    }
  });

  // Close modals
  document.addEventListener("click", (e) => {
    const closer = e.target.closest("[data-close-modal]");
    if (closer) {
      $(`#${closer.dataset.closeModal}`).classList.add("hidden");
    }
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      $("#modal-job").classList.add("hidden");
      $("#modal-import").classList.add("hidden");
    }
  });

  // Job status & notes
  $("#mj-status").addEventListener("change", async (e) => {
    if (!state.currentJob) return;
    await api(`/api/jobs/${state.currentJob.id}/status`, {
      method: "POST",
      body: JSON.stringify({ status: e.target.value }),
    });
    showToast("Статус обновлён");
    loadDashboard();
    loadJobs();
  });
  $("#btn-save-notes").addEventListener("click", async () => {
    if (!state.currentJob) return;
    await api(`/api/jobs/${state.currentJob.id}/status`, {
      method: "POST",
      body: JSON.stringify({ status: $("#mj-status").value, notes: $("#mj-notes").value }),
    });
    showToast("Заметка сохранена");
  });

  // Studio actions
  $("#btn-generate-app").addEventListener("click", generateCurrentApplication);
  $$(".subtab").forEach((btn) => {
    btn.addEventListener("click", () => {
      $$(".subtab").forEach((b) => b.classList.remove("active"));
      $$(".studio-subpanel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      $(`#studio-panel-${btn.dataset.studioTab}`).classList.add("active");
    });
  });

  $("#btn-copy-cl").addEventListener("click", async () => {
    await navigator.clipboard.writeText($("#st-cover-letter").value || "");
    showToast("Сопроводительное письмо скопировано!");
  });
  $("#btn-copy-cv").addEventListener("click", async () => {
    if (!state.currentApp) return;
    await navigator.clipboard.writeText(buildPlainCVText(state.currentApp.cv_json || {}));
    showToast("Текст резюме скопирован!");
  });
  $("#btn-print-cv").addEventListener("click", () => {
    if (!state.currentApp) return;
    $("#print-cv-root").innerHTML = `<div class="cv-sheet">${$("#cv-preview-sheet").innerHTML}</div>`;
    window.print();
  });

  // Direct Email Application (SMTP + real PDF attachment)
  $("#btn-apply-email").addEventListener("click", async () => {
    if (!state.currentJob) return;
    const toEmail = $("#ap-email").value.trim();
    const subject = $("#ap-subject").value.trim();
    const coverLetter = $("#st-cover-letter").value.trim();
    const st = $("#ap-status");
    if (!toEmail) {
      st.textContent = "Укажи Email работодателя (если его нет в вакансии — используй кнопку «Подать на сайте»)";
      st.classList.add("error");
      return;
    }
    const btn = $("#btn-apply-email");
    btn.disabled = true;
    st.textContent = "Генерируем PDF-резюме и отправляем письмо...";
    st.classList.remove("error");
    try {
      const res = await api(`/api/jobs/${state.currentJob.id}/apply-email`, {
        method: "POST",
        body: JSON.stringify({
          to_email: toEmail,
          subject,
          cover_letter: coverLetter,
          language: $("#st-lang").value,
          include_ams_note: $("#st-ams").checked,
        }),
      });
      st.textContent = `✅ ${res.message}`;
      $("#mj-status").value = "applied";
      showToast(res.message, 5000);
      await Promise.all([loadDashboard(), loadJobs()]);
      openJobModal(state.currentJob.id);
    } catch (err) {
      st.textContent = err.message;
      st.classList.add("error");
    } finally {
      btn.disabled = false;
    }
  });

  // Fallback: Open in macOS Mail.app (mailto:)
  $("#btn-apply-mailto").addEventListener("click", () => {
    const to = encodeURIComponent($("#ap-email").value.trim());
    const subj = encodeURIComponent($("#ap-subject").value.trim());
    const body = encodeURIComponent($("#st-cover-letter").value.trim());
    window.location.href = `mailto:${to}?subject=${subj}&body=${body}`;
    showToast("Открыто в почтовом клиенте — не забудь прикрепить скачанный PDF!");
  });

  // Portal Quick-Apply (Download PDF + copy cover letter + open apply URL)
  $("#btn-apply-portal").addEventListener("click", async () => {
    if (!state.currentJob) return;
    const st = $("#ap-status");
    st.textContent = "Готовим PDF-резюме и копируем письмо...";
    st.classList.remove("error");
    try {
      const res = await api(`/api/jobs/${state.currentJob.id}/prepare-portal-apply`, {
        method: "POST",
        body: JSON.stringify({
          language: $("#st-lang").value,
          include_ams_note: $("#st-ams").checked,
          mark_applied: true,
        }),
      });
      await navigator.clipboard.writeText($("#st-cover-letter").value || res.cover_letter || "").catch(() => {});
      // Trigger PDF download
      const a = document.createElement("a");
      a.href = res.pdf_url;
      a.download = "";
      document.body.appendChild(a);
      a.click();
      a.remove();
      if (res.apply_url && res.apply_url.startsWith("http")) {
        window.open(res.apply_url, "_blank", "noopener");
      }
      $("#mj-status").value = "applied";
      st.textContent = "✅ PDF скачан, письмо скопировано в буфер, форма вакансии открыта в новой вкладке!";
      showToast("Готово к подаче! PDF скачан, письмо в буфере обмена.", 5000);
      await Promise.all([loadDashboard(), loadJobs()]);
    } catch (err) {
      st.textContent = err.message;
      st.classList.add("error");
    }
  });

  // Import modal
  $("#btn-import").addEventListener("click", () => $("#modal-import").classList.remove("hidden"));
  $("#form-import-url").addEventListener("submit", async (e) => {
    e.preventDefault();
    const url = $("#imp-url").value.trim();
    const st = $("#imp-status");
    st.textContent = "Загружаем и анализируем страницу...";
    st.classList.remove("error");
    try {
      const res = await api("/api/jobs/import-url", { method: "POST", body: JSON.stringify({ url }) });
      $("#imp-url").value = "";
      st.textContent = "";
      $("#modal-import").classList.add("hidden");
      await Promise.all([loadDashboard(), loadJobs()]);
      openJobModal(res.job.id);
      showToast("Вакансия добавлена и проверена!");
    } catch (err) {
      st.textContent = `Не удалось загрузить ссылку (${err.message}). Попробуй вставить текст ниже.`;
      st.classList.add("error");
    }
  });
  $("#form-import-text").addEventListener("submit", async (e) => {
    e.preventDefault();
    const st = $("#imp-status");
    try {
      const res = await api("/api/jobs/import-text", {
        method: "POST",
        body: JSON.stringify({
          title: $("#imp-title").value,
          company: $("#imp-company").value,
          location: $("#imp-location").value,
          is_remote: $("#imp-remote").checked,
          url: $("#imp-manual-url").value,
          description: $("#imp-desc").value,
        }),
      });
      e.target.reset();
      $("#imp-location").value = "Wien";
      $("#modal-import").classList.add("hidden");
      await Promise.all([loadDashboard(), loadJobs()]);
      openJobModal(res.job.id);
      showToast("Вакансия добавлена!");
    } catch (err) {
      st.textContent = err.message;
      st.classList.add("error");
    }
  });

  // Exclusions CRUD
  $("#form-add-exclusion").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/exclusions", {
        method: "POST",
        body: JSON.stringify({
          phrase: $("#ex-phrase").value,
          category: $("#ex-category").value,
          mode: $("#ex-mode").value,
          note: $("#ex-note").value,
        }),
      });
      $("#ex-phrase").value = "";
      $("#ex-note").value = "";
      await Promise.all([loadExclusions(), loadDashboard(), loadJobs()]);
      showToast("Правило добавлено, вакансии пересчитаны");
    } catch (err) {
      showToast(err.message, 4000);
    }
  });
  $("#exclusions-list").addEventListener("change", async (e) => {
    const row = e.target.closest(".ex-row");
    if (!row) return;
    const id = row.dataset.ruleId;
    const updates = {};
    if (e.target.classList.contains("ex-toggle")) updates.enabled = e.target.checked ? 1 : 0;
    if (e.target.classList.contains("ex-mode-select")) updates.mode = e.target.value;
    await api(`/api/exclusions/${id}`, { method: "PATCH", body: JSON.stringify(updates) });
    await Promise.all([loadExclusions(), loadDashboard(), loadJobs()]);
    showToast("Правило обновлено");
  });
  $("#exclusions-list").addEventListener("click", async (e) => {
    if (!e.target.classList.contains("ex-delete")) return;
    const row = e.target.closest(".ex-row");
    await api(`/api/exclusions/${row.dataset.ruleId}`, { method: "DELETE" });
    await Promise.all([loadExclusions(), loadDashboard(), loadJobs()]);
    showToast("Правило удалено");
  });
  $("#btn-reevaluate").addEventListener("click", async () => {
    const res = await api("/api/exclusions/reevaluate", { method: "POST", body: "{}" });
    await Promise.all([loadDashboard(), loadJobs()]);
    showToast(`Пересчитано: ${res.recalc.updated} (подходит: ${res.recalc.matched}, отсеяно: ${res.recalc.excluded})`);
  });

  // Profile save + photo upload + GitHub import
  async function runGithubImport({ userInput, tokenInput, msgEl, targetForm }) {
    const ghUser = (userInput.value || "").trim();
    const ghToken = tokenInput ? (tokenInput.value || "").trim() : "";
    if (!ghUser && !ghToken) {
      msgEl.textContent = "Укажи логин GitHub или ссылку на профиль";
      msgEl.classList.add("error");
      return;
    }
    msgEl.textContent = "Загружаем репозитории с GitHub...";
    msgEl.classList.remove("error");
    try {
      const res = await api("/api/profile/import-github", {
        method: "POST",
        body: JSON.stringify({ github_username: ghUser, github_token: ghToken, save_to_profile: false }),
      });
      if (targetForm.elements.github_url && res.github_url) {
        targetForm.elements.github_url.value = res.github_url;
      }
      if (targetForm.elements.projects && res.projects_text) {
        const curProj = targetForm.elements.projects.value.trim();
        targetForm.elements.projects.value = curProj ? `${curProj}\n${res.projects_text}` : res.projects_text;
      }
      if (targetForm.elements.ai_skills && res.skills_text) {
        const curSkills = targetForm.elements.ai_skills.value
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean);
        const merged = Array.from(new Set([...curSkills, ...res.skills]));
        targetForm.elements.ai_skills.value = merged.join(", ");
      }
      msgEl.textContent = `Готово! Найдено репо: ${res.total_repos_scanned}, добавлено проектов: ${res.selected_count} (${res.skills.slice(0, 6).join(", ")}). Не забудь сохранить профиль.`;
      showToast(`Загружено проектов с GitHub: ${res.selected_count}`);
    } catch (err) {
      msgEl.textContent = err.message;
      msgEl.classList.add("error");
    }
  }

  $("#btn-import-github").addEventListener("click", () =>
    runGithubImport({
      userInput: $("#gh-username"),
      tokenInput: $("#gh-token"),
      msgEl: $("#gh-import-msg"),
      targetForm: $("#form-profile"),
    })
  );
  $("#btn-onb-import-gh").addEventListener("click", () =>
    runGithubImport({
      userInput: $("#onb-gh-user"),
      tokenInput: null,
      msgEl: $("#onb-gh-msg"),
      targetForm: $("#form-onboarding"),
    })
  );

  $("#profile-photo-input").addEventListener("change", (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      state.profile.photo_data_url = reader.result;
      const preview = $("#profile-photo-preview");
      preview.src = reader.result;
      preview.classList.remove("hidden");
    };
    reader.readAsDataURL(file);
  });
  $("#btn-clear-photo").addEventListener("click", () => {
    state.profile.photo_data_url = "";
    $("#profile-photo-preview").classList.add("hidden");
    $("#profile-photo-input").value = "";
  });
  $("#form-profile").addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = { completed: true, photo_data_url: state.profile.photo_data_url || "" };
    for (const field of e.target.elements) {
      if (field.name) payload[field.name] = field.value;
    }
    const res = await api("/api/profile", { method: "POST", body: JSON.stringify(payload) });
    state.profile = res.profile;
    $("#profile-save-status").textContent = "Профиль сохранён!";
    showToast("Профиль обновлён");
    setTimeout(() => ($("#profile-save-status").textContent = ""), 3000);
  });

  // Onboarding form
  $("#form-onboarding").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target.elements;
    await api("/api/profile", {
      method: "POST",
      body: JSON.stringify({
        completed: true,
        full_name: f.full_name.value,
        email: f.email.value,
        phone: f.phone.value,
        address: f.address.value,
        ai_skills: f.ai_skills.value,
        projects: f.projects.value,
        github_url: f.github_url.value,
      }),
    });
    if (f.gemini_api_key.value.trim()) {
      await api("/api/settings", {
        method: "POST",
        body: JSON.stringify({ gemini_api_key: f.gemini_api_key.value.trim() }),
      });
    }
    $("#modal-onboarding").classList.add("hidden");
    await loadDashboard();
    showToast("Профиль готов! Запускаем первый сбор вакансий...");
    triggerScan();
  });
  $("#btn-skip-onboarding").addEventListener("click", async () => {
    await api("/api/profile", { method: "POST", body: JSON.stringify({ completed: true }) });
    $("#modal-onboarding").classList.add("hidden");
  });

  // Settings save + tests + scheduler
  $("#form-settings").addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = {};
    for (const field of e.target.elements) {
      if (!field.name) continue;
      if (field.type === "checkbox") payload[field.name] = field.checked;
      else if (field.type === "number") payload[field.name] = Number(field.value);
      else payload[field.name] = field.value;
    }
    const res = await api("/api/settings", { method: "POST", body: JSON.stringify(payload) });
    state.settings = res.settings;
    $("#hdr-max-commute").textContent = state.settings.max_commute_min || 60;
    $("#f-commute").value = state.settings.max_commute_min || 60;
    $("#f-commute-val").textContent = `${state.settings.max_commute_min || 60} мин`;
    $("#settings-save-status").textContent = "Настройки сохранены и применены!";
    await Promise.all([loadDashboard(), loadJobs()]);
    setTimeout(() => ($("#settings-save-status").textContent = ""), 3000);
  });

  $("#btn-test-gemini").addEventListener("click", async () => {
    const f = $("#form-settings").elements;
    const msg = $("#gemini-test-msg");
    msg.textContent = "Проверяем...";
    msg.classList.remove("error");
    const res = await api("/api/test/gemini", {
      method: "POST",
      body: JSON.stringify({
        gemini_api_key: f.gemini_api_key.value,
        gemini_model: f.gemini_model.value,
      }),
    });
    msg.textContent = res.message;
    msg.classList.toggle("error", !res.ok);
  });

  $("#btn-load-gemini-models").addEventListener("click", async () => {
    const f = $("#form-settings").elements;
    const msg = $("#gemini-test-msg");
    msg.textContent = "Загружаем список моделей...";
    msg.classList.remove("error");
    const res = await api("/api/gemini/models", {
      method: "POST",
      body: JSON.stringify({ gemini_api_key: f.gemini_api_key.value }),
    });
    if (res.ok && res.models.length) {
      $("#gemini-models-list").innerHTML = res.models
        .map((m) => `<option value="${esc(m)}">${esc(m)}</option>`)
        .join("");
    }
    msg.textContent = res.message;
    msg.classList.toggle("error", !res.ok);
  });

  $("#btn-test-tg").addEventListener("click", async () => {
    const f = $("#form-settings").elements;
    const msg = $("#tg-test-msg");
    msg.textContent = "Отправляем...";
    msg.classList.remove("error");
    const res = await api("/api/test/telegram", {
      method: "POST",
      body: JSON.stringify({
        telegram_bot_token: f.telegram_bot_token.value,
        telegram_chat_id: f.telegram_chat_id.value,
      }),
    });
    msg.textContent = res.message;
    msg.classList.toggle("error", !res.ok);
  });

  $("#btn-send-digest").addEventListener("click", async () => {
    const f = $("#form-settings").elements;
    const msg = $("#tg-test-msg");
    msg.textContent = "Отправляем сводку...";
    msg.classList.remove("error");
    const res = await api("/api/test/telegram", {
      method: "POST",
      body: JSON.stringify({
        telegram_bot_token: f.telegram_bot_token.value,
        telegram_chat_id: f.telegram_chat_id.value,
        send_digest: true,
      }),
    });
    msg.textContent = res.message;
    msg.classList.toggle("error", !res.ok);
  });

  // SMTP presets & test button
  $$(".smtp-preset").forEach((btn) => {
    btn.addEventListener("click", () => {
      const f = $("#form-settings").elements;
      f.smtp_host.value = btn.dataset.host;
      f.smtp_port.value = btn.dataset.port;
      f.smtp_use_ssl.checked = btn.dataset.ssl === "1";
      showToast(`Подставлен пресет ${btn.textContent}`);
    });
  });

  $("#btn-test-smtp").addEventListener("click", async () => {
    const f = $("#form-settings").elements;
    const msg = $("#smtp-test-msg");
    msg.textContent = "Отправляем тестовое письмо...";
    msg.classList.remove("error");
    const res = await api("/api/test/smtp", {
      method: "POST",
      body: JSON.stringify({
        smtp_host: f.smtp_host.value,
        smtp_port: Number(f.smtp_port.value || 465),
        smtp_user: f.smtp_user.value,
        smtp_password: f.smtp_password.value,
        smtp_use_ssl: f.smtp_use_ssl.checked,
      }),
    });
    msg.textContent = res.message;
    msg.classList.toggle("error", !res.ok);
  });

  $("#btn-install-sched").addEventListener("click", async () => {
    const time = $("#sched-time").value || "07:30";
    const res = await api("/api/scheduler/install", {
      method: "POST",
      body: JSON.stringify({ daily_scan_time: time }),
    });
    const el = $("#sched-msg");
    el.textContent = res.message || (res.ok ? "Автозапуск включён!" : "Ошибка установки");
    el.classList.toggle("error", !res.ok);
    $("#sched-status-label").textContent = res.scheduler?.installed ? `✅ Включён (ежедневно в ${time})` : "⏸ Выключен";
  });

  $("#btn-remove-sched").addEventListener("click", async () => {
    const res = await api("/api/scheduler/remove", { method: "POST", body: "{}" });
    const el = $("#sched-msg");
    el.textContent = res.message || "Автозапуск отключён";
    el.classList.toggle("error", !res.ok);
    $("#sched-status-label").textContent = "⏸ Выключен";
  });
}

function resetFilters(reload = true) {
  $("#f-query").value = "";
  $("#f-category").value = "all";
  $("#f-remote").value = "all";
  $("#f-language").value = "all";
  $("#f-hours").value = "";
  $("#f-status").value = "all";
  $("#f-sort").value = "score";
  const mc = state.settings.max_commute_min || 60;
  $("#f-commute").value = mc;
  $("#f-commute-val").textContent = `${mc} мин`;
  $("#f-only-today").checked = false;
  $("#f-show-excluded").checked = false;
  if (reload) loadJobs();
}

document.addEventListener("DOMContentLoaded", init);
