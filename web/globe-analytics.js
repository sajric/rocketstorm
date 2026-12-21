import { currentLanguage, t } from "./i18n.js";

// The API supplies location names, not country codes. Leave mobile platforms
// unmapped instead of attributing them to the nearest coastal country.
const regions = new Map([
  ["USA", "US"], ["People's Republic of China", "CN"], ["Japan", "JP"],
  ["New Zealand", "NZ"], ["French Guiana", "FR"], ["Russian Federation", "RU"],
  ["Republic of Kazakhstan", "KZ"], ["India", "IN"], ["South Korea", "KR"],
  ["Federative Republic of Brazil", "BR"], ["Andøya Spaceport", "NO"],
  ["Bowen Orbital Spaceport", "AU"], ["SaxaVord Spaceport", "GB"],
  ["Haiyang Oriental Spaceport", "CN"]
]);

function country(name) {
  return regions.get(name?.split(",").at(-1).trim());
}

function indexSites({ launches, locations }) {
  const sites = new Map();
  // Prefer a real pad coordinate over the per-pad SQL maxima.
  for (const row of [...launches.items, ...(locations?.items ?? [])]) {
    const name = row.location_name;
    if (!name || name === "Unknown Location") continue;
    if (!sites.has(name)) sites.set(name, { name, code: country(name) });
    const site = sites.get(name);
    if (site.lat != null || row.latitude == null || row.longitude == null) continue;
    const lat = Number(row.latitude);
    const lng = Number(row.longitude);
    if (Math.abs(lat) <= 90 && Math.abs(lng) <= 180) Object.assign(site, { lat, lng });
  }
  return [...sites.values()];
}

function summarize(data, matches) {
  const items = data.launches.items.filter(row => matches(row.location_name));
  const locations = new Map();
  const orbits = new Map();
  const risks = new Map((data.risk?.items ?? []).map(row => [row.launch_id, row.risk_level]));
  const counts = { low: 0, moderate: 0, high: 0, unknown: 0 };
  const speeds = [];
  const gusts = [];
  let weather = 0;
  for (const row of items) {
    const name = row.location_name;
    const orbit = row.orbit_name?.trim() || "Low Earth Orbit (LEO)";
    locations.set(name, (locations.get(name) ?? 0) + 1);
    orbits.set(orbit, (orbits.get(orbit) ?? 0) + 1);
    counts[risks.get(row.id) ?? "unknown"]++;
    if (row.weather_hour_utc != null) weather++;
    if (row.wind_speed_10m != null) speeds.push(Number(row.wind_speed_10m));
    if (row.wind_gusts_10m != null) gusts.push(Number(row.wind_gusts_10m));
  }
  const ranked = map => [...map].sort((a, b) => b[1] - a[1]);
  return {
    launches: { ...data.launches, items, total_count: items.length },
    sum: {
      launches_with_weather: weather,
      avg_wind_speed_kmh: speeds.length ? +(speeds.reduce((a, b) => a + b) / speeds.length).toFixed(2) : null,
      max_wind_gusts_kmh: gusts.length ? Math.max(...gusts) : null
    },
    locations: { items: ranked(locations).map(([location_name, launches_count]) => ({ location_name, launches_count })) },
    orbits: { items: ranked(orbits).map(([orbit_name, count]) => ({ orbit_name, count })) },
    risk: data.risk && { ...data.risk, summary_counts: counts }
  };
}

// The pinned standalone Globe.gl distribution includes Three.js and OrbitControls.
function loadRenderer() {
  return new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = "https://cdn.jsdelivr.net/npm/globe.gl@2.41.6/dist/globe.gl.min.js";
    script.integrity = "sha384-Ji++59LFHVnH80WrdwURE36DMEXC//2dKqfTs24dDYMlqEjTi0m+XbquFhnAU/4g";
    script.crossOrigin = "anonymous";
    const timer = setTimeout(() => {
      script.remove();
      reject(new Error("Globe.gl timeout"));
    }, 10000);
    script.onload = () => {
      clearTimeout(timer);
      resolve(window.Globe);
    };
    script.onerror = () => {
      clearTimeout(timer);
      reject(new Error("Globe.gl unavailable"));
    };
    document.head.append(script);
  });
}

// Static Natural Earth 1:110m Admin 0 boundaries (public domain).
async function boundaries() {
  const response = await fetch(new URL("./countries.json", import.meta.url), {
    signal: AbortSignal.timeout(8000)
  });
  if (!response.ok) throw new Error("Missing country geometry");
  return response.json();
}

export function createAnalyticsGlobe(onChange) {
  const canvas = document.getElementById("globeCanvas");
  const selector = document.getElementById("globeFilter");
  const reset = document.getElementById("globeReset");
  const message = document.getElementById("globeMessage");
  let sites = [];
  let countries = new Set();
  let selected = "";
  let world;
  let failed = false;
  let loaded = false;
  let names;
  let observer;
  let introFrame;

  function stopIntro() {
    cancelAnimationFrame(introFrame);
  }

  function startIntro() {
    const lng = Math.random() * 360 - 180;
    const view = { lat: 26, lng, altitude: 2.2 };
    world.pointOfView(view);
    if (!canvas.clientWidth || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const start = performance.now();
    function spin(now) {
      const progress = Math.max(0, Math.min(1, (now - start) / 3700));
      const eased = 1 - (1 - progress) ** 2;
      world.pointOfView({ ...view, lng: lng + 65 * eased });
      if (progress < 1) introFrame = requestAnimationFrame(spin);
    }
    introFrame = requestAnimationFrame(spin);
  }

  function matches(name) {
    return selected === "site:" + name || selected === "country:" + country(name);
  }

  function paint() {
    const points = sites.filter(site => site.lat != null);
    message.dataset.i18n = failed ? "globeOffline" : !loaded || !world ? "globeLoading"
      : points.length ? "globeHelp" : "globeEmpty";
    message.textContent = t(message.dataset.i18n);
    if (!world) return;
    world.pointsData(points)
      .pointColor(site => matches(site.name) ? "#ffac29" : "#00e4ed")
      .polygonCapColor(({ code }) => selected === "country:" + code ? "#ffb84d"
        : countries.has(code) ? "#469ccb" : "#96bed3");
  }

  function localize() {
    names = new Intl.DisplayNames([currentLanguage], { type: "region" });
    selector.replaceChildren(new Option(t("globeAll"), ""));
    function group(key, entries) {
      if (!entries.length) return;
      const element = document.createElement("optgroup");
      element.label = t(key);
      entries.sort((a, b) => a[0].localeCompare(b[0], currentLanguage));
      for (const [label, value] of entries) element.append(new Option(label, value));
      selector.append(element);
    }
    group("globeCountries", [...countries].map(code => [names.of(code), "country:" + code]));
    group("globeSites", sites.map(site => [site.name, "site:" + site.name]));
    selector.value = selected;
    if (selector.selectedIndex < 0) selected = selector.value = "";
    reset.disabled = !selected;
    selector.disabled = !sites.length;
  }

  function select(value) {
    stopIntro();
    selected = selector.value = value;
    reset.disabled = !value;
    const target = sites.find(site => site.lat != null && matches(site.name));
    if (world && target) world.pointOfView({ lat: target.lat, lng: target.lng, altitude: 1.6 }, 550);
    paint();
    onChange();
  }

  selector.addEventListener("change", () => select(selector.value));
  reset.addEventListener("click", () => select(""));
  document.addEventListener("translationsapplied", localize);

  function fallback() {
    stopIntro();
    failed = true;
    observer?.disconnect();
    world?.pauseAnimation();
    world = null;
    canvas.replaceChildren();
    paint();
  }

  Promise.all([loadRenderer(), boundaries()]).then(([Globe, polygons]) => {
    world = new Globe(canvas, { animateIn: false })
      .width(canvas.clientWidth || 640).height(canvas.clientHeight || 400)
      .backgroundColor("rgba(0,0,0,0)").atmosphereColor("#57b8ff")
      .showGraticules(true).polygonsData(polygons).polygonsTransitionDuration(0)
      .polygonAltitude(0.004).polygonStrokeColor(() => "#d5efff")
      .polygonLabel(({ code }) => countries.has(code) ? names.of(code) : "")
      .onPolygonClick(({ code }) => {
        if (countries.has(code)) select("country:" + code);
      })
      .pointsTransitionDuration(0).pointAltitude(0.028).pointRadius(0.85)
      .pointLabel(site => {
        const label = document.createElement("span");
        label.textContent = site.name;
        return label;
      })
      .onPointClick(site => select("site:" + site.name));
    world.globeMaterial().color.set("#153d64");
    const controls = world.controls();
    controls.enableZoom = controls.enableRotate = true;
    controls.minDistance = 115;
    controls.maxDistance = 480;
    controls.addEventListener("start", stopIntro);
    canvas.addEventListener("pointerdown", stopIntro, { capture: true });
    if (selected) select(selected);
    else startIntro();
    world.renderer().domElement.addEventListener("webglcontextlost", fallback, { once: true });
    observer = new ResizeObserver(() => {
      if (!world) return;
      if (!canvas.clientWidth) {
        stopIntro();
        return world.pauseAnimation();
      }
      world.width(canvas.clientWidth).height(canvas.clientHeight).resumeAnimation();
    });
    observer.observe(canvas);
    paint();
  }).catch(fallback);

  return {
    update(data) {
      loaded = true;
      sites = indexSites(data);
      countries = new Set(sites.map(site => site.code).filter(Boolean));
      localize();
      paint();
    },
    filteredData(data) {
      return selected ? summarize(data, matches) : data;
    }
  };
}
