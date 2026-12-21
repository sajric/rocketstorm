import { createLaunchLab } from "./globe-lab.js";
import { createAnalyticsGlobe } from "./globe-analytics.js";
import { t, currentLanguage, applyTranslations } from "./i18n.js";

const API_BASE = location.port === "18081" ? "http://localhost:18080" : "http://localhost:8000";

function ui(label, params) {
  const value = t("ui." + label, params);
  return value === "ui." + label ? label : value;
}

let pending = 0;
let lastLanguage = currentLanguage;
let dashboardData = null;
let healthState = { type: "checking" };

const globe = createAnalyticsGlobe(() => {
  document.getElementById("locationFilter").value = "";
  renderDashboard();
});

function renderTranslatedData() {
  if (healthState.type === "ok") {
    document.getElementById("healthStatus").textContent =
      t("healthApiDb", { status: healthState.status, database: ui(healthState.database) });
  } else if (healthState.type === "degraded") {
    document.getElementById("healthStatus").textContent =
      t("healthDegraded", { status: healthState.statusCode });
  } else if (healthState.type === "unavailable") {
    document.getElementById("healthStatus").textContent = t("healthUnavailable");
  } else {
    document.getElementById("healthStatus").textContent = t("healthChecking");
  }

  if (healthState.replica && healthState.replica.status !== "disabled") {
    const {status, lag_bytes} = healthState.replica;
    const label = status === "streaming" ? t("replicaLive") : t("replicaFallback");
    $("healthStatus").append(" · " + label + (lag_bytes == null ? "" : " (" + lag_bytes + " B)"));
  }
  if (healthState.sources) {
    const status = Object.entries(healthState.sources).map(([key,v]) =>
      ui(key) + " / " + ui(v.latest || "unknown")).join("  |  ");
    $("healthStatus").append(" \u00b7 " + ui("Last import") + " \u00b7 " + status);
  }
  if (lastLanguage !== currentLanguage) {
    lastLanguage = currentLanguage;
    if (session) $("identity").textContent = session.user.username + " \u00b7 " + ui(session.user.role);
    if (dashboardData) chart(dashboardData.series);
    if (panel && session?.user.role === "admin") showPanel().catch(e => $("notice").textContent = ui(e.message));
    if ($("editAccount").open) $("editorTitle").textContent = ui(editing ? "Edit profile" : "New account");
  }
  renderDashboard();
}

async function checkHealth() {
  const el = document.getElementById("healthStatus");
  try {
    const r = await fetch(`${API_BASE}/health`, { signal: AbortSignal.timeout(7000) });
    const d = await r.json();
    if (r.ok) {
      healthState = { type: "ok", status: d.status, database: d.database, replica: d.replica, sources: d.sources };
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
    const path=new URL(url);
    for (const [k,v] of filters) path.searchParams.set(k,v);
    if (!session) path.pathname = path.pathname.replace("/api/v1/", "/api/v1/public/");
    const response = await (session ? authorized : fetch)(path, { signal: controller.signal });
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

async function fetchAllLaunches(version) {
  const pageSize = 200;
  const maxPages = 50;
  const items = [];
  let lastSyncedAt = null;
  let partial = false;

  for (let page = 0; page < maxPages; page++) {
    if (version !== revision) break;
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

let revision=0;
async function loadDashboard() {
  const version=++revision;
  checkHealth();
  const [sum, risk, launches, locations, orbits, series] = await Promise.all([
    fetchJson(`${API_BASE}/api/v1/analytics/weather-summary`),
    fetchJson(`${API_BASE}/api/v1/analytics/wind-risk`),
    fetchAllLaunches(version),
    fetchJson(`${API_BASE}/api/v1/analytics/by-location`),
    fetchJson(`${API_BASE}/api/v1/analytics/orbits-breakdown`),
    fetchJson(API_BASE+"/api/v1/analytics/trends")
  ]);

  if (revision!==version) return;
  chart(series);
  $("sites").replaceChildren(...(locations?.items??[]).map(r=>new Option(r.location_name,r.location_name)));
  $("dashboard").hidden=false;
  dashboardData = { sum, risk, launches, locations, orbits, series };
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

const $ = id => document.getElementById(id);
let session, refreshPromise, editing;
let panel = "", page = 1, role = "", source = "launches";
let filters = new URLSearchParams();

function signOut() {
  session = dashboardData = null;
  $("dashboard").hidden = $("signed").hidden = $("adminDesk").hidden = true;
  $("access").hidden = false;
  $("loginForm").hidden = true;
  $("adminPanel").replaceChildren();
  $("sites").replaceChildren();
  $("editAccount").close();
  $("period").reset();
  $("locationFilter").value = "";
  $("globeReset").click();
  filters = new URLSearchParams();
  role = "";
  page = 1;
  panel = "";
  $("trends").replaceChildren();
  for (const tab of $("adminActions").children) tab.removeAttribute("aria-pressed");
  $("notice").textContent = "";
  loadDashboard();
}

async function unpack(response) {
  if (response.status === 204) return;
  const data = await response.json();
  if (!response.ok) throw new Error(data.error?.message || "Request failed");
  return data;
}

async function authorized(url, options = {}) {
  const send = () => fetch(url, {...options, headers: {...options.headers, Authorization:"Bearer "+session.access_token}});
  const original = session;
  const r = await send();
  if (!session) throw new Error("Signed out");
  if (r.status !== 401) return r;
  if (session === original) {
    refreshPromise ??= json("/auth/refresh","POST",{refresh_token:session.refresh_token},false)
      .then(data => { if (session === original) session = data; })
      .catch(error => { if (session === original) signOut(); throw error; })
      .finally(() => {refreshPromise=null;});
    await refreshPromise;
  }
  if (!session) throw new Error("Signed out");
  return send();
}

async function json(path, method="GET", body, secure=true) {
  const url = API_BASE+"/api/v1"+path;
  return unpack(await (secure ? authorized : fetch)(url, {
    method, signal: AbortSignal.timeout(20000), headers: {"Content-Type":"application/json"},
    body: JSON.stringify(body)
  }));
}

function action(fn) {
  return async event => {
    event.preventDefault();
    $("notice").textContent = "";
    pending++;
    $("busy").hidden = false;
    $("notice").classList.remove("success");
    try { await fn(event); }
    catch (error) { $($("editAccount").open ? "editError":"notice").textContent = ui(error instanceof TypeError ? "Request failed" : error.message); }
    finally { $("busy").hidden = --pending === 0; }
  };
}

$("access").onclick = () => {
  const form = $("loginForm");
  form.hidden = !form.hidden;
  $("access").setAttribute("aria-expanded", String(!form.hidden));
  if (!form.hidden) $("authUser").focus();
  else form.reset();
};

$("loginForm").onsubmit = action(async event => {
  const data = await json(event.submitter?.id === "signup" ? "/auth/register" : "/auth/login",
    "POST",{username:$("authUser").value.trim(),password:$("authPass").value},false);
  $("loginForm").reset();
  session = data;
  $("access").hidden = true;
  $("access").setAttribute("aria-expanded", "false");
  $("identity").textContent = data.user.username+ " \u00b7 "+ui(data.user.role);
  $("loginForm").hidden = true;
  $("signed").hidden = false;
  $("adminDesk").hidden = data.user.role !== "admin";
  $("siteQuery").value = data.user.preferred_location || "";
  await applyFilters();
});

$("logout").onclick = action(async () => {
  try { await json("/auth/logout","POST",{refresh_token:session.refresh_token},false); }
  finally { signOut(); }
});

function editor(user) {
  editing = user;
  $("editError").textContent = "";
  $("editorTitle").textContent = ui(user ? "Edit profile" : "New account");
  $("editName").value = user?.username || "";
  $("editPass").value = "";
  $("editPass").required = !user;
  $("preferred").value = user?.preferred_location || "";
  $("roleField").hidden = session.user.role !== "admin" || user?.id === session.user.id;
  $("newRole").value = user?.role || "user";
  $("locationField").hidden = !user;
  $("deleteUser").hidden = !user;
  $("editAccount").showModal();
}
$("profile").onclick = () => editor(session.user);
$("cancelEdit").onclick = () => $("editAccount").close();
$("deleteUser").onclick = action(async () => {
  if (!confirm(ui("Deactivate this account and end all its sessions?"))) return;
  await json("/users/"+editing.id,"DELETE");
  $("editAccount").close();
  if (editing.id === session.user.id) signOut();
  else await showPanel();
});
$("userForm").onsubmit = action(async () => {
  const body = {username:$("editName").value.trim()};
  if ($("editPass").value) body.password = $("editPass").value;
  if (!editing) await json("/users","POST",{...body,role:$("newRole").value});
  else {
    const path = "/users/"+editing.id;
    const updated = await json(path,"PUT",{...body,preferred_location:$("preferred").value.trim()});
    if (editing.role !== $("newRole").value) await json(path+"/role","PUT",{role:$("newRole").value});
    if (session.user.id === editing.id) {
      if (body.password) { signOut(); return; }
      session.user = updated;
      $("identity").textContent = updated.username+ " \u00b7 "+ui(updated.role);
      $("siteQuery").value = updated.preferred_location;
      await applyFilters();
    }
  }
  $("editAccount").close();
  $("notice").classList.add("success");
  $("notice").textContent = ui("Saved");
  if (panel) await showPanel();
});

function table(rows, fields, edit=false) {
  const wrap = document.createElement("div");
  wrap.className = "table-wrap";
  const table = document.createElement("table");
  const heading = table.insertRow();
  for (const key of fields) heading.append(Object.assign(document.createElement("th"),{textContent:ui(({username:"Username",role:"Role"})[key] || key.replaceAll("_"," "))}));
  for (const row of rows) {
    const tr = table.insertRow();
    for (const key of fields) tr.insertCell().textContent = row[key] && (["role","latest","status"].includes(key) || (key==="name" && fields.includes("latest"))) ? ui(row[key]) : row[key] ?? "\u2014";
    if (edit) tr.insertCell().append(button("Edit",()=>editor(row)));
  }
  wrap.append(rows.length ? table : ui("No records yet."));
  return wrap;
}

function button(label, fn) {
  const b = document.createElement("button");
  b.textContent = ui(label);
  b.onclick = action(fn);
  return b;
}

let panelVersion = 0;
async function showPanel() {
  const version = ++panelVersion;
  const root = document.createDocumentFragment();
  const bar = document.createElement("div");
  bar.className = "row";
  root.append(bar);
  const paging = count => {
    if (page>1) bar.append(button("Previous",()=>{page--;return showPanel();}));
    bar.append(ui("Page")+" "+page);
    if (count===10) bar.append(button("Next",()=>{page++;return showPanel();}));
  };
  if (panel==="users") {
    const data = await json("/users?limit=10&page="+page+(role?"&role="+role:""));
    bar.append(button("+ Account",()=>editor(null)));
    for (const value of ["","user","admin"]) bar.append(button((role===value?"\u2713 ":"")+ui(value||"All"),()=>{
      role=value;page=1;return showPanel();
    }));
    paging(data.items.length);
    root.append(table(data.items,["id","username","role","preferred_location","created_at"],true));
  } else if (panel==="runs") {
    const health = await unpack(await fetch(API_BASE+"/health"));
    for (const key of ["launches","weather"]) bar.append(button((source===key?"\u2713 ":"")+ui(key),()=>{
      source=key;page=1;return showPanel();
    }));
    bar.append(button(ui("Run")+" "+ui(source),async ()=>{
      const run=await json("/etl/"+source+"/run","POST");
      $("notice").classList.add("success");
      $("notice").textContent=ui("Queued #{id}. Refresh history to check progress.", {id:run.run_id});
      page=1;await showPanel();
    }),button("Refresh history",showPanel));
    const data=await json("/etl/"+source+"/history?limit=10&page="+page);
    paging(data.items.length);
    root.append(table(Object.entries(health.sources).map(([name,v])=>({name,...v})),
      ["name","latest","last_success","age_seconds","last_error_at","last_error"]));
    root.append(table(data.items,["id","status","started_at","finished_at","fetched","launches_upserted","weather_upserted","error_message"]));
  } else if (panel==="usage") {
    const data=await json("/admin/usage");
    for (const key of ["routes","users"]) root.append(ui(key==="routes"?"Endpoint":"User ID"),
      table(data[key],["label","requests","errors","error_percent"]));
  } else if (panel==="raw") {
    const data=await json("/launches?limit=10&offset="+(page-1)*10);
    paging(data.items.length);
    root.append(table(data.items,Object.keys(data.items[0]||{})));
  }
  if (session?.user.role==="admin" && version===panelVersion) $("adminPanel").replaceChildren(root);
}
$("adminActions").onclick = action(event=>{
  if (!event.target.dataset.panel) return;
  for (const tab of $("adminActions").children) tab.setAttribute("aria-pressed", String(tab === event.target));
  panel=event.target.dataset.panel;page=1;return showPanel();
});

async function applyFilters() {
  const args = {start:$("fromDate").value,end:$("toDate").value,site:$("siteQuery").value.trim()};
  if (args.start && args.end && args.start>args.end) throw new Error("Check the date range.");
  filters = new URLSearchParams(Object.entries(args).filter(([,v])=>v));
  return loadDashboard();
}
$("period").onsubmit=action(applyFilters);
$("allDates").onclick=action(()=>{$("period").reset();return applyFilters();});
function chart(data) {
  const box=$("trends");
  box.replaceChildren();
  if (!data) { box.textContent=ui("Trend data unavailable"); return; }
  const points=data.items.filter(row=>row.month);
  const title=document.createElement("h2");
  title.textContent=ui("trendTitle");
  box.append(title);
  if (!points.length) { box.append(ui("No matching launches.")); return; }
  const peak = key => Math.max(4, Math.ceil(Math.max(...points.map(p => Number(p[key]))) / 4) * 4);
  const countMax = peak("launches"), windMax = peak("wind");
  const step = Math.max(46, 810 / points.length);
  const width = step * points.length + 88;
  const x = i => 44 + step * (i + .5);
  const y = (v, max) => 184 - 160 * v / max;
  const format = n => Number(n).toLocaleString(currentLanguage, {maximumFractionDigits:1});
  const sample = row => (row.launches - row.missing_wind) + "/" + row.launches;
  const speed = row => row.wind == null ? "—" : format(row.wind) + " km/h";
  const label = row => [row.month, row.launches + " " + ui("launches"), speed(row),
    ui("Coverage") + " " + sample(row)].join("  ·  ");
  const legend = document.createElement("div");
  legend.className = "trendLegend";
  for (const text of [ui("launches"), ui("wind") + " (km/h)"]) {
    legend.append(Object.assign(document.createElement("strong"), {textContent:text}));
  }
  const graph = document.createElement("div");
  graph.className = "plot";
  const grid = [0,.25,.5,.75,1].map(k => {
    const h = y(k,1);
    return `<path d="M37 ${h} H${width-37}" stroke="#c6d9e7"/>
      <text x="29" y="${h+4}" text-anchor="end" fill="#115f98">${k*countMax}</text>
      <text x="${width-29}" y="${h+4}" fill="#a23c13">${k*windMax}</text>`;
  }).join("");
  const bars = [], lines = [], dots = [], targets = [];
  points.forEach((row,i) => {
    const cx = x(i), top = y(row.launches,countMax), cy = y(row.wind,windMax);
    const prev = points[i-1];
    bars.push(`<rect x="${cx-14}" y="${top}" width="28" height="${184-top}" rx="4" fill="#80bee6"/>
      <text transform="translate(${cx-13},200) rotate(37)" fill="#334d68">${escapeHtml(row.month)}</text>`);
    if (row.wind != null) {
      const month = s => Number(s.slice(0,4))*12 + Number(s.slice(5));
      if (prev?.wind != null && month(row.month) === month(prev.month)+1) {
        lines.push(`<line x1="${x(i-1)}" y1="${y(prev.wind,windMax)}" x2="${cx}" y2="${cy}" stroke="#b94413" stroke-width="3"/>`);
      }
      dots.push(`<circle cx="${cx}" cy="${cy}" r="5" stroke="#a5360a" stroke-width="2.5" fill="${row.missing_wind ? "white" : "#eb6829"}"/>`);
    }
    targets.push(`<rect tabindex="0" role="img" aria-label="${escapeHtml(label(row))}" x="${cx-step/2}" width="${step}" y="8" height="230" fill="transparent"/>`);
  });
  graph.innerHTML = `<svg width="${width}" height="244" font-size="12">${[...grid,...bars,...lines,...dots,...targets].join("")}</svg>`;
  const readout = document.createElement("output");
  readout.textContent = label(points.filter(p => p.wind != null && !p.missing_wind).at(-1) || points.at(-1));
  graph.querySelectorAll("[tabindex]").forEach((el,i) => {
    const show = () => { readout.textContent = label(points[i]); };
    for (const event of ["pointerenter","focus","click"]) el.addEventListener(event, show);
  });
  box.append(ui("trendHelp"),legend,graph,readout);
  const details=document.createElement("details");
  details.append(Object.assign(document.createElement("summary"),{textContent:ui("Coverage")}),
    table(points.map(row=>({...row,wind:speed(row),Coverage:sample(row)})),["month","launches","wind","Coverage","missing_wind"]));
  box.append(details);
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
applyTranslations();
$("busy").hidden = false;
loadDashboard().finally(() => { $("busy").hidden = pending > 0; });
