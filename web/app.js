import { createLaunchLab } from "./globe-lab.js";
import { createAnalyticsGlobe } from "./globe-analytics.js";
import { t, currentLanguage, applyTranslations } from "./i18n.js";

const API_BASE = "http://localhost:8000";
let jwtToken = null;
let dashboardData = null;
let healthState = { type: "checking" };
let authInfoState = null;
let adminOutputState = null;

const globe = createAnalyticsGlobe(() => {
  document.getElementById("locationFilter").value = "";
  renderDashboard();
});

function renderTranslatedData() {
  if (healthState.type === "ok") {
    document.getElementById("healthStatus").textContent =
      t("healthApiDb", { status: healthState.status, database: healthState.database });
  } else if (healthState.type === "degraded") {
    document.getElementById("healthStatus").textContent =
      t("healthDegraded", { status: healthState.statusCode });
  } else if (healthState.type === "unavailable") {
    document.getElementById("healthStatus").textContent = t("healthUnavailable");
  } else {
    document.getElementById("healthStatus").textContent = t("healthChecking");
  }

  if (authInfoState) {
    document.getElementById("authInfo").textContent = t(authInfoState.key, authInfoState.params);
  } else {
    document.getElementById("authInfo").textContent = t("authRequired");
  }

  renderDashboard();
  renderAdminOutput();
}

async function checkHealth() {
  const el = document.getElementById("healthStatus");
  try {
    const r = await fetch(`${API_BASE}/health`, { signal: AbortSignal.timeout(7000) });
    const d = await r.json();
    if (r.ok) {
      healthState = { type: "ok", status: d.status, database: d.database };
    } else {
      healthState = { type: "degraded", statusCode: r.status };
    }
  } catch {
    healthState = { type: "unavailable" };
  }
  applyTranslations();
}

async function fetchJson(url, timeoutMs = 7000) {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(url, { signal: controller.signal });
    if (!response.ok) {
      console.warn(`Request failed (${response.status}): ${url}`);
      return null;
    }
    return await response.json();
  } catch (error) {
    console.warn(`Request unavailable: ${url}`, error);
    return null;
  } finally {
    clearTimeout(timeoutId);
  }
}

function summarizeLaunches(rows, lastSyncedAt, partial) {
  const uniqueItems = new Map();
  const weatherFields = ["temperature_2m", "wind_speed_10m", "cloud_cover"];
  const weatherCoverage = item => weatherFields.filter(field => item[field] != null).length;
  rows.forEach(item => {
    const current = uniqueItems.get(item.id);
    if (!current || weatherCoverage(item) > weatherCoverage(current)) uniqueItems.set(item.id, item);
  });
  const items = Array.from(uniqueItems.values());
  return { items, total_count: items.length, last_synced_at: lastSyncedAt, partial };
}

async function fetchAllLaunches() {
  const pageSize = 200;
  const maxPages = 50;
  const items = [];
  let lastSyncedAt = null;
  let partial = false;

  for (let page = 0; page < maxPages; page++) {
    const offset = page * pageSize;
    const response = await fetchJson(`${API_BASE}/api/v1/launches?limit=${pageSize}&offset=${offset}`);
    if (!response || !Array.isArray(response.items)) {
      partial = true;
      break;
    }
    items.push(...response.items);
    lastSyncedAt = response.last_synced_at || lastSyncedAt;
    if (response.items.length < pageSize) return summarizeLaunches(items, lastSyncedAt, partial);
  }

  if (items.length === pageSize * maxPages) partial = true;
  return summarizeLaunches(items, lastSyncedAt, partial);
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, character => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;"
  })[character]);
}

function formatTimestamp(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString(currentLanguage);
}

async function loadDashboard() {
  checkHealth();
  const [sum, risk, launches, locations, orbits] = await Promise.all([
    fetchJson(`${API_BASE}/api/v1/analytics/weather-summary`),
    fetchJson(`${API_BASE}/api/v1/analytics/wind-risk`),
    fetchAllLaunches(),
    fetchJson(`${API_BASE}/api/v1/analytics/by-location`),
    fetchJson(`${API_BASE}/api/v1/analytics/orbits-breakdown`)
  ]);

  dashboardData = { sum, risk, launches, locations, orbits };
  globe.update(dashboardData);
  renderDashboard();
}

function renderOutcomes(launches) {
  const section = document.getElementById("outcomes");
  section.replaceChildren();
  if (launches.partial) {
    section.textContent = t("analyticsUnavailable");
    return;
  }
  const status = (row, re) => [row.status_name,row.status_abbrev].some(s => re.test(String(s || "").trim()));
  const cancelled = launches.items.filter(row => status(row,/^(?:launch )?cancelled$|^(?:launch )?canceled$|^cancel$/i));
  const failed = launches.items.filter(row => status(row,/^(?:launch )?failure$|^failed$|^f$/i));
  function group(rows,key) {
    const panel = document.createElement("article");
    panel.className = "outcome";
    const heading = document.createElement("h2");
    heading.textContent = t(key) + " · " + rows.length;
    panel.append(heading);
    section.append(panel);
    if (!rows.length) {
      panel.append(t("noCancellations"));
      return;
    }
    // Generic Launch Library descriptions and weather measurements do not establish cause.
    const counts = [0,0,0];
    for (const row of rows) {
      const detail = row.reason_detail || "";
      if (!detail || /either the launch vehicle|under investigation|unknown|undetermined|placeholder|^elevated wind/i.test(detail)) counts[2]++;
      else if (/\b(weather|winds?|gusts?|rain|storm|lightning|clouds?|shear|wx)\b/i.test(detail)) counts[0]++;
      else if (["technical","range_or_payload","other_known"].includes(row.reason_category)) counts[1]++;
      else counts[2]++;
    }
    const grid = document.createElement("div");
    counts.forEach((count,i) => {
      const cell = document.createElement("div");
      const percent = document.createElement("strong");
      percent.textContent = (count/rows.length).toLocaleString(currentLanguage,{style:"percent",maximumFractionDigits:1});
      cell.append(percent, t("cause"+i)+" · "+count);
      grid.append(cell);
    });
    panel.append(grid);
  }
  group(cancelled,"cancelHeading");
  if (failed.length) group(failed,"failureHeading");
}

function renderDashboard() {
  if (!dashboardData) return;
  const { sum, risk, launches, locations, orbits } = globe.filteredData(dashboardData);
  renderOutcomes(launches);
  const launchCount = launches.total_count ?? 0;
  const launchCountEl = document.getElementById("statusLaunchCount");
  launchCountEl.textContent = `${launchCount}${launches.partial ? "+" : ""}`;
  launchCountEl.title = launches.partial
    ? t("launchCountPartial", { count: launchCount })
    : t("totalLaunches");
  document.getElementById("statusLastSynced").textContent = formatTimestamp(launches.last_synced_at);
  document.getElementById("summaryCards").innerHTML = `
    <div class="card"><div class="muted">${t("totalLaunches")}</div><div class="val">${launchCount}${launches.partial ? "+" : ""}</div></div>
    <div class="card"><div class="muted">${t("launchesWithWeather")}</div><div class="val">${sum?.launches_with_weather ?? "—"}</div></div>
    <div class="card"><div class="muted">${t("averageWind")}</div><div class="val">${sum?.avg_wind_speed_kmh ?? "—"} km/h</div></div>
    <div class="card"><div class="muted">${t("maxWindGust")}</div><div class="val">${sum?.max_wind_gusts_kmh ?? "—"} km/h</div></div>
  `;

  const locationItems = Array.isArray(locations?.items) ? locations.items.slice(0, 4) : [];
  const orbitItems = Array.isArray(orbits?.items) ? orbits.items.slice(0, 4) : [];
  const riskCounts = risk?.summary_counts;
  const locationContent = locations
    ? (locationItems.length
      ? locationItems.map(item => `<div class="summary-item"><span>${escapeHtml(item.location_name)}</span><strong>${item.launches_count ?? 0}</strong></div>`).join("")
      : `<span class="muted">${t("noLocations")}</span>`)
    : `<span class="muted">${t("analyticsUnavailable")}</span>`;
  const orbitContent = orbits
    ? (orbitItems.length
      ? orbitItems.map(item => `<div class="summary-item"><span>${escapeHtml(item.orbit_name)}</span><strong>${item.count ?? 0}</strong></div>`).join("")
      : `<span class="muted">${t("noOrbitData")}</span>`)
    : `<span class="muted">${t("analyticsUnavailable")}</span>`;
  const windRiskContent = riskCounts
    ? ["low", "moderate", "high", "unknown"].map(level =>
      `<div class="summary-item"><span class="badge ${level}">${t(`risk${level.charAt(0).toUpperCase()}${level.slice(1)}`)}</span><strong>${riskCounts[level] ?? 0}</strong></div>`
    ).join("")
    : `<span class="muted">${t("analyticsUnavailable")}</span>`;
  document.getElementById("analyticsSummary").innerHTML = `
    <div class="card"><div class="muted">${t("topLocations")}</div><div class="summary-list">${locationContent}</div></div>
    <div class="card"><div class="muted">${t("orbitBreakdown")}</div><div class="summary-list">${orbitContent}</div></div>
    <div class="card"><div class="muted">${t("windRiskSummary")}</div><div class="summary-list">${windRiskContent}</div></div>
  `;

  const riskById = new Map((Array.isArray(risk?.items) ? risk.items : []).map(item => [item.launch_id, item]));
  const tbody = document.getElementById("launchesBody");
  const locationFilter = document.getElementById("locationFilter").value.trim().toLocaleLowerCase();
  const visibleItems = (launches.items || [])
    .filter(item => !locationFilter || String(item.location_name || "").toLocaleLowerCase().includes(locationFilter))
    .slice(0, 50);
  tbody.innerHTML = visibleItems.map(item => {
    const rk = riskById.get(item.id) || { risk_level: "unknown", reasons: [] };
    const windTxt = (item.wind_speed_10m != null || item.wind_gusts_10m != null)
      ? `${item.wind_speed_10m ?? "-"} / ${item.wind_gusts_10m ?? "-"}`
      : t("noWeatherData");
    const hasWeather = ["temperature_2m", "wind_speed_10m", "cloud_cover"].every(field => item[field] != null);
    const validRiskLevel = ["low", "moderate", "high", "unknown"].includes(rk.risk_level)
      ? rk.risk_level
      : "unknown";
    return `
      <tr>
        <td><strong>${escapeHtml(item.name)}</strong></td>
        <td>${escapeHtml(item.net_utc || "—")}</td>
        <td>${escapeHtml(item.location_name || "—")}</td>
        <td>${item.temperature_2m ?? "—"}</td>
        <td>${escapeHtml(windTxt)}</td>
        <td>${item.cloud_cover ?? "—"}</td>
        <td><span class="badge ${hasWeather ? "weather-ok" : "weather-missing"}">${t(hasWeather ? "weatherAvailable" : "weatherIncomplete")}</span></td>
        <td><span class="badge ${validRiskLevel}" title="${escapeHtml((rk.reasons || []).join(" "))}">${t(`risk${validRiskLevel.charAt(0).toUpperCase()}${validRiskLevel.slice(1)}`)}</span></td>
      </tr>
    `;
  }).join("");
}

function clearSession() {
  jwtToken = null;
  authInfoState = null;
  document.getElementById("authInfo").textContent = t("authRequired");
}

async function authenticate(register) {
  const username = document.getElementById("authUser").value.trim();
  const field = document.getElementById("authPass");
  const password = field.value;
  const headers = { "Content-Type": "application/json" };
  if (register && jwtToken) headers.Authorization = "Bearer " + jwtToken;
  if (!register) clearSession();
  adminOutputState = null;
  renderAdminOutput();
  const response = await fetch(API_BASE + "/api/v1/auth/" + (register ? "register" : "login"), {
    signal: AbortSignal.timeout(15000), method: "POST", headers,
    body: JSON.stringify(register ? { username, password, role: "admin" } : { username, password })
  });
  field.value = "";
  if (!response.ok) {
    if (response.status === 401) clearSession();
    const key = response.status === 422 ? "authInvalid" : response.status === 409 ? "authDuplicate"
      : response.status === 401 && !register ? "authWrong" : "authLoginRequired";
    adminOutputState = response.status >= 500 ? { type: "networkError" } : { type: "message", key };
    renderAdminOutput();
    return;
  }
  const d = await response.json();
  jwtToken = d.access_token;
  authInfoState = {
    key: register ? "authRegistered" : "authLoggedIn",
    params: { username: d.user.username, role: d.user.role }
  };
  applyTranslations();
}

function renderAdminOutput() {
  const output = document.getElementById("adminOutput");
  if (!adminOutputState) {
    output.innerHTML = "";
    return;
  }

  if (adminOutputState.type === "message") {
    output.textContent = t(adminOutputState.key);
    return;
  }
  if (adminOutputState.type === "requestError") {
    output.textContent = t("etlRequestFailed", { status: adminOutputState.status });
    return;
  }
  if (adminOutputState.type === "networkError") {
    output.textContent = t("etlNetworkError");
    return;
  }
  if (adminOutputState.type === "triggered") {
    output.textContent = t("etlTriggered", { limit: adminOutputState.limit });
    return;
  }
  if (adminOutputState.type === "accepted") {
    output.textContent = t("etlAccepted");
    return;
  }

  const runs = adminOutputState.items;
  if (!runs.length) {
    output.textContent = t("etlNoRuns");
    return;
  }

  const statusInfo = value => {
    const statusKey = {
      running: "etlStatusRunning",
      success: "etlStatusSuccess",
      failed: "etlStatusFailed"
    }[String(value || "").toLowerCase()];
    return {
      label: statusKey ? t(statusKey) : t("etlStatusUnknown"),
      className: ["running", "success", "failed"].includes(String(value || "").toLowerCase())
        ? String(value).toLowerCase()
        : "unknown"
    };
  };
  output.innerHTML = `
    <div class="admin-output-heading">${t("etlRunsHeading", { count: runs.length })}</div>
    <div class="admin-table-wrap">
      <table class="admin-table">
        <thead>
          <tr>
            <th>${t("etlRunId")}</th>
            <th>${t("etlRunStatus")}</th>
            <th>${t("etlStartedAt")}</th>
            <th>${t("etlFinishedAt")}</th>
            <th>${t("etlLaunchesUpserted")}</th>
            <th>${t("etlWeatherUpserted")}</th>
            <th>${t("etlRunError")}</th>
          </tr>
        </thead>
        <tbody>${runs.map(run => {
          const status = statusInfo(run.status);
          return `<tr>
            <td>${escapeHtml(run.id ?? "—")}</td>
            <td><span class="badge ${status.className}">${status.label}</span></td>
            <td>${escapeHtml(formatTimestamp(run.started_at))}</td>
            <td>${escapeHtml(formatTimestamp(run.finished_at))}</td>
            <td>${escapeHtml(run.launches_upserted ?? "—")}</td>
            <td>${escapeHtml(run.weather_upserted ?? "—")}</td>
            <td>${escapeHtml(run.error_message || "—")}</td>
          </tr>`;
        }).join("")}</tbody>
      </table>
    </div>
  `;
}

async function loadEtlRuns() {
  if (!jwtToken) {
    adminOutputState = { type: "message", key: "authLoginRequired" };
    renderAdminOutput();
    return;
  }
  try {
    const r = await fetch(`${API_BASE}/api/v1/admin/etl/runs`, {
      signal: AbortSignal.timeout(60000),
      headers: { "Authorization": `Bearer ${jwtToken}` }
    });
    if (!r.ok) {
      if (r.status === 401) clearSession();
      adminOutputState = { type: "requestError", status: r.status };
    } else {
      const d = await r.json();
      adminOutputState = { type: "runs", items: Array.isArray(d.items) ? d.items : [] };
    }
  } catch {
    adminOutputState = { type: "networkError" };
  }
  renderAdminOutput();
}

async function triggerEtl() {
  if (!jwtToken) {
    adminOutputState = { type: "message", key: "authLoginRequired" };
    renderAdminOutput();
    return;
  }
  try {
    const r = await fetch(`${API_BASE}/api/v1/admin/etl/run?launch_limit=100`, {
      signal: AbortSignal.timeout(60000),
      method: "POST",
      headers: { "Authorization": `Bearer ${jwtToken}` }
    });
    if (!r.ok) {
      if (r.status === 401) clearSession();
      adminOutputState = { type: "requestError", status: r.status };
    } else {
      const d = await r.json();
      adminOutputState = d.status === "triggered"
        ? { type: "triggered", limit: d.launch_limit ?? 100 }
        : { type: "accepted" };
    }
  } catch {
    adminOutputState = { type: "networkError" };
  }
  renderAdminOutput();
}

const lab = createLaunchLab();
const modeSwitch = document.getElementById("modeSwitch");
const modeButtons = document.querySelectorAll("nav [data-mode]");

function setMode(mode) {
  document.body.dataset.mode = mode;
  for (const panel of document.querySelectorAll("main")) panel.hidden = panel.id !== mode;
  for (const button of modeButtons) button.setAttribute("aria-pressed", button.dataset.mode === mode);
  modeSwitch.setAttribute("aria-checked", mode === "lab");
  lab.setActive(mode === "lab");
  if (mode === "lab") introduce(document.querySelector('[role="tab"][aria-selected="true"]').id);
  else document.getElementById("missionIntro").hidden = true;
}

for (const button of modeButtons) {
  button.addEventListener("click", () => setMode(button.dataset.mode));
}

let dragStart = null;
let dragged = false;
modeSwitch.addEventListener("pointerdown", event => {
  if (!event.isPrimary || event.button !== 0) return;
  modeSwitch.setPointerCapture(event.pointerId);
  dragStart = event.clientX;
  dragged = false;
});
modeSwitch.addEventListener("pointermove", event => {
  if (dragStart === null || !modeSwitch.hasPointerCapture(event.pointerId)) return;
  if (Math.abs(event.clientX - dragStart) < 4 && !dragged) return;
  dragged = true;
  const rect = modeSwitch.getBoundingClientRect();
  const fraction = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
  modeSwitch.style.setProperty("--offset", fraction * 100 + "%");
});
modeSwitch.addEventListener("pointerup", event => {
  if (dragged && modeSwitch.hasPointerCapture(event.pointerId)) {
    const rect = modeSwitch.getBoundingClientRect();
    setMode(event.clientX >= rect.left + rect.width / 2 ? "lab" : "analytics");
  }
});
modeSwitch.addEventListener("lostpointercapture", () => {
  dragStart = null;
  modeSwitch.style.removeProperty("--offset");
});
modeSwitch.addEventListener("click", event => {
  if (!dragged || event.detail === 0) setMode(document.body.dataset.mode === "lab" ? "analytics" : "lab");
  dragged = false;
});

const tabs = [...document.querySelectorAll('[role="tab"]')];
let introTimer;
function introduce(id) {
  const intro = document.getElementById("missionIntro");
  clearTimeout(introTimer);
  intro.textContent = {
    earth: "Can you put a satellite into Earth orbit without wasting fuel?",
    lunar: "Can you deliver a capsule full of supplies to the Moon?",
    mars: "Want to learn how to send a rocket to Mars?"
  }[id];
  intro.hidden = false;
  introTimer = setTimeout(() => { intro.hidden = true; }, 3200);
}
document.addEventListener("pointerdown", () => { document.getElementById("missionIntro").hidden = true; });
function selectTab(selected) {
  for (const tab of tabs) {
    tab.setAttribute("aria-selected", tab === selected);
    tab.tabIndex = tab === selected ? 0 : -1;
  }
  document.getElementById("lesson").setAttribute("aria-labelledby", selected.id);
  lab.setMission(selected.id);
  introduce(selected.id);
}

tabs.forEach((tab, index) => {
  tab.addEventListener("click", () => selectTab(tab));
  tab.addEventListener("keydown", event => {
    const next = { ArrowLeft: index - 1, ArrowRight: index + 1, Home: 0, End: tabs.length - 1 }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    const target = tabs[(next + tabs.length) % tabs.length];
    target.focus();
    selectTab(target);
  });
});

document.addEventListener("translationsapplied", renderTranslatedData);
document.getElementById("locationFilter").addEventListener("input", renderDashboard);
document.getElementById("loadDashboard").addEventListener("click", loadDashboard);
for (const [id, action] of Object.entries({ loginUser: () => authenticate(false), registerAdmin: () => authenticate(true), loadEtlRuns, triggerEtl })) {
  document.getElementById(id).addEventListener("click", async () => {
    const buttons = document.querySelectorAll("#loginUser, #registerAdmin, #loadEtlRuns, #triggerEtl");
    buttons.forEach(button => button.disabled = true);
    try {
      await action();
    } catch {
      adminOutputState = { type: "networkError" };
      renderAdminOutput();
    } finally {
      buttons.forEach(button => button.disabled = false);
    }
  });
}

applyTranslations();
loadDashboard();
