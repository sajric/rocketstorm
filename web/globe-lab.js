import { t, currentLanguage } from "./i18n.js";

import { createHangar } from "./hangar.js";

// Fixed educational examples, independent of the currently loaded launch records.
const sites = [
  ["ES", "Valencia", 39.46, -0.32, "labSpain"],
  ["GF", "Kourou", 5.24, -52.77, "labAtlantic"],
  ["US", "Cape Canaveral", 28.56, -80.58, "labAtlantic"],
  ["NO", "Andøya", 69.29, 16.02, "labNorth"],
  ["JP", "Tanegashima", 30.4, 130.97, "labPacific"],
  ["NZ", "Māhia", -39.26, 177.86, "labPacific"]
].map(([code, name, lat, lng, note]) => ({ code, name, lat, lng, note }));

const missions = {
  earth: { note: "labOrbit", color: "#57ecff", reach: 0, duration: 3900 },
  lunar: { note: "labMoon", color: "#e5dcff", reach: .38, duration: 5100 },
  mars: { note: "labMars", color: "#ff9066", reach: .73, duration: 6400 }
};
const radians = Math.PI / 180;

// Exaggerated crosswind during ascent. Guidance removes the offset smoothly.
function drift(u, speed) {
  const phase = Math.min(1, u / .62);
  return speed / 30 * (4 * phase * (1 - phase)) ** 2;
}

export function createLaunchLab() {
  const stage = document.getElementById("labStage");
  const selector = document.getElementById("labSite");
  const launch = document.getElementById("labLaunch");
  const hint = document.getElementById("labHint");
  const status = document.getElementById("labStatus");
  const wind = document.getElementById("labWind");
  const storm = document.getElementById("labStorm");
  const decision = document.getElementById("labDecision");
  const gauge = document.getElementById("labGauge");
  let flightWind = 0;
  const live = document.getElementById("labLive");
  const refresh = document.getElementById("labRefresh");
  const reading = document.getElementById("labReading");
  let request, report, timer;
  const windLimit = 30; // Illustrative game rule, in km/h.
  const weather = new Map(sites.map((s, i) => [
    s.code, { speed: [12, 18, 24, 42, 16, 35][i], storm: s.code === "JP" }
  ]));
  let site = sites[0];
  let mission = missions.earth;
  let active = false;
  let started = false;
  let view;
  let frame;
  let progress = 0;
  let flying = false;
  const hangar = createHangar(() => progress ? reset() : showWeather());

  async function updateReport() {
    clearTimeout(timer);
    request?.abort();
    request = report = null;
    if (!active || !live.checked) return;
    const controller = new AbortController();
    request = controller;
    showWeather();
    const timeout = setTimeout(() => controller.abort(), 9000);
    try {
      const url = new URL("https://api.open-meteo.com/v1/forecast");
      url.search = new URLSearchParams({
        latitude: site.lat, longitude: site.lng, current: "wind_speed_10m,weather_code",
        wind_speed_unit: "kmh", timeformat: "unixtime"
      });
      let response;
      for (let attempt = 0; attempt < 3; attempt++) {
        try {
          response = await fetch(url, { signal: controller.signal, cache: "no-store" });
          if (response.status < 500 && response.status !== 429) break;
        } catch (error) {
          if (controller.signal.aborted || attempt === 2) throw error;
        }
        if (attempt < 2) await new Promise(resolve => setTimeout(resolve, 400 * 2 ** attempt));
      }
      if (!response.ok) throw new Error("Weather unavailable");
      const { current, current_units } = await response.json();
      if (request !== controller) return;
      const { wind_speed_10m: speed, weather_code: code, time } = current;
      const age = Date.now() - time * 1000;
      if (!Number.isFinite(speed) || speed < 0 || current_units.wind_speed_10m !== "km/h" ||
          !Number.isInteger(time) || age < -60000 || age > 1800000 ||
          ![0,1,2,3,45,48,51,53,55,56,57,61,63,65,66,67,71,73,75,77,80,81,82,85,86,95,96,99].includes(code)) {
        throw new Error("Invalid weather");
      }
      report = { speed, storm: code >= 95, time };
      timer = setTimeout(updateReport, Math.min(900000, 1800001 - age));
    } catch {
      if (request === controller) report = null;
    } finally {
      clearTimeout(timeout);
      if (request === controller) {
        request = null;
        showWeather();
      }
    }
  }

  function canLaunch() {
    const conditions = live.checked ? report : weather.get(site.code);
    return !!view && !flying && hangar.ready() && !!conditions && !conditions.storm && conditions.speed <= windLimit
      && (!live.checked || Date.now() - conditions.time * 1000 <= 1800000);
  }

  function showWeather() {
    hangar.render(flying);
    selector.disabled = flying;
    const sample = live.checked ? report : weather.get(site.code);
    gauge.hidden = !sample;
    if (sample) {
      gauge.dataset.storm = String(sample.storm);
      gauge.dataset.calm = String(!sample.speed);
      gauge.style.setProperty("--gust", 36 / (8 + sample.speed) + "s");
      document.getElementById("labGaugeText").textContent =
        (sample.storm ? t("labStorm") : t("labWind")) + " · " +
        sample.speed.toLocaleString(currentLanguage) + " km/h";
    }
    live.disabled = flying;
    refresh.disabled = flying || !!request;
    document.getElementById("labManual").hidden = live.checked;
    document.getElementById("labReport").hidden = !live.checked;
    launch.disabled = !canLaunch();
    if (live.checked) {
      reading.textContent = report ? site.name + " · " +
        new Date(report.time * 1000).toISOString().slice(11, 16) + " UTC · " +
        t("labWind") + " " + report.speed.toLocaleString(currentLanguage) + " km/h" : "";
      const reasons = [];
      if (report?.storm) reasons.push(t("labStorm"));
      if (report?.speed > windLimit) reasons.push(t("labWind") + " > " + windLimit + " km/h");
      decision.dataset.blocked = String(!request && (!report || reasons.length > 0));
      decision.textContent = request ? t("labFetching") : !report ? t("labUnavailable")
        : reasons.length ? "NO-GO · " + reasons.join(" · ")
        : "GO · " + t("labClear", { limit: windLimit });
      return;
    }
    const conditions = weather.get(site.code);
    wind.value = conditions.speed;
    storm.checked = conditions.storm;
    wind.disabled = storm.disabled = flying;
    const speed = conditions.speed + " km/h";
    document.getElementById("labSpeed").value = speed;
    wind.setAttribute("aria-valuetext", speed);
    const reasons = [];
    if (conditions.speed > windLimit) reasons.push(t("labHighWind", { limit: windLimit }));
    if (conditions.storm) reasons.push(t("labLightning"));
    decision.dataset.blocked = String(reasons.length > 0);
    decision.textContent = reasons.length ? "NO-GO · " + reasons.join(" ")
      : (hangar.ready() ? "GO · " : "✓ ") + t("labClear", { limit: windLimit });
  }

  function restartWeather() {
    updateReport();
    reset();
  }
  live.addEventListener("change", restartWeather);
  refresh.addEventListener("click", restartWeather);

  function changeWeather() {
    weather.set(site.code, { speed: wind.valueAsNumber, storm: storm.checked });
    if (progress === 1) reset();
    else showWeather();
  }
  wind.addEventListener("input", changeWeather);
  storm.addEventListener("change", changeWeather);

  function translate() {
    showWeather();
    selector.replaceChildren(...sites.map(s => new Option(t("labRegion" + s.code) + " · " + s.name, s.code)));
    selector.value = site.code;
    document.getElementById("labBoost").textContent = t("labBoost", {
      speed: Math.round(465.1 * Math.cos(site.lat * radians)),
      angle: Math.abs(site.lat).toLocaleString(currentLanguage, { maximumFractionDigits: 1 })
    });
    document.getElementById("labCorridor").textContent = t(site.note);
    status.textContent = flying ? t("labFlight") : progress === 0 ? t(mission.note)
      : hangar.summary() + " · " + t(mission.note) + " " +
        t(flightWind ? "labDrift" : "labCalm", { speed: flightWind.toLocaleString(currentLanguage) });
    document.getElementById("labReference").hidden = !flightWind;
  }

  function reset() {
    cancelAnimationFrame(frame);
    progress = 0;
    flightWind = 0;
    flying = false;
    translate();
    if (active && view) view.prepare(site, mission, 0);
  }

  function choose(next) {
    site = next;
    restartWeather();
  }

  selector.addEventListener("change", () => choose(sites[selector.selectedIndex]));
  document.addEventListener("translationsapplied", translate);
  launch.addEventListener("click", () => {
    if (live.checked && report && Date.now() - report.time * 1000 > 1800000) {
      updateReport();
      return;
    }
    if (!canLaunch()) return;
    hangar.start();
    flightWind = (live.checked ? report : weather.get(site.code)).speed;
    progress = 0;
    view.prepare(site, mission, flightWind, hangar.model());
    flying = true;
    translate();
    stage.scrollIntoView({ block: "center", behavior: "instant" });
    const start = performance.now();
    const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
    function tick(now) {
      progress = reduced ? 1 : Math.max(0, Math.min(1, (now - start) / mission.duration));
      view.draw(progress);
      if (progress < 1) frame = requestAnimationFrame(tick);
      else {
        flying = false;
        hangar.finish();
        translate();
      }
    }
    frame = requestAnimationFrame(tick);
  });

  function useDiagram() {
    stage.replaceChildren();
    view = diagram(stage);
    hint.dataset.i18n = "labFallback";
    hint.textContent = t("labFallback");
    reset();
  }

  async function initialize() {
    let timer;
    try {
      const assets = import("https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.js")
        .then(async T => {
          // NASA Blue Marble, distributed with three-globe's example imagery.
          const texture = await new T.TextureLoader().loadAsync(new URL("./earth-lab.jpg", import.meta.url).href);
          return { T, texture };
        });
      const timeout = new Promise((_, reject) => {
        timer = setTimeout(() => reject(new Error("Lab load timeout")), 12000);
      });
      const { T, texture } = await Promise.race([assets, timeout]);
      view = earthView(stage, T, texture, choose, useDiagram);
      hint.dataset.i18n = "labHint";
      hint.textContent = t("labHint");
      reset();
    } catch {
      useDiagram();
    } finally {
      clearTimeout(timer);
    }
  }

  new ResizeObserver(() => {
    if (active && view && stage.clientWidth) view.draw(progress);
  }).observe(stage);

  return {
    setActive(value) {
      if (active === value) return;
      active = value;
      updateReport();
      if (value && !started) {
        started = true;
        initialize();
      }
      reset();
    },
    setMission(id) {
      hangar.setMission(id);
      mission = missions[id];
      reset();
    }
  };
}

function earthView(stage, T, texture, choose, fallback) {
  const renderer = new T.WebGLRenderer({ alpha: true, antialias: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  const canvas = renderer.domElement;
  canvas.addEventListener("webglcontextlost", fallback, { once: true });
  stage.append(canvas);
  const scene = new T.Scene();
  const camera = new T.OrthographicCamera(-2, 2, 2, -2, .1, 20);
  camera.position.z = 6;
  const system = new T.Group();
  scene.add(system, new T.AmbientLight(0xffffff, 1.15));
  const sun = new T.DirectionalLight(0xfff5df, 2.45);
  sun.position.set(-3, 4, 4);
  scene.add(sun);
  texture.colorSpace = T.SRGBColorSpace;
  const sphere = new T.SphereGeometry(1, 96, 64);
  system.add(new T.Mesh(sphere, new T.MeshPhongMaterial({ map: texture, shininess: 12 })));
  const air = new T.Mesh(sphere, new T.ShaderMaterial({
    transparent: true, depthWrite: false, side: T.BackSide, blending: T.AdditiveBlending,
    vertexShader: `varying float rim;
      void main(){
        rim = smoothstep(0., .45, -(normalMatrix * normal).z);
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.);
      }`,
    fragmentShader: `varying float rim;
      void main(){ gl_FragColor = vec4(.12,.58,1.,rim); }`
  }));
  air.scale.setScalar(1.07);
  system.add(air);

  const up = new T.Vector3(0, 1, 0);
  const forward = new T.Vector3(0, 0, 1);
  function normal(site) {
    const lat = site.lat * radians, lon = site.lng * radians;
    return new T.Vector3(Math.cos(lat) * Math.cos(lon), Math.sin(lat), -Math.cos(lat) * Math.sin(lon));
  }
  const markers = sites.map(site => {
    const button = document.createElement("button");
    button.className = "lab-pin";
    button.title = site.name;
    button.setAttribute("aria-label", site.name);
    button.addEventListener("click", () => choose(site));
    stage.append(button);
    return { button, site, position: normal(site) };
  });

  const rocket = new T.Group();
  function part(geometry, color, y) {
    const mesh = new T.Mesh(geometry, new T.MeshBasicMaterial({ color }));
    mesh.position.y = y;
    rocket.add(mesh);
    return mesh;
  }
  part(new T.CylinderGeometry(.019, .021, .083, 16), "#f6fcff", 0);
  part(new T.ConeGeometry(.02, .046, 16), "#ff7659", .064);
  part(new T.CylinderGeometry(.019, .034, .032, 8), "#ff7659", -.034);
  const flame = part(new T.ConeGeometry(.016, .065, 12), "#ffcc58", -.08);
  flame.rotation.x = Math.PI;
  const boosters = [-1, 1].map(side => {
    const booster = part(new T.CylinderGeometry(.009, .013, .085, 10), "#dae8ff", -.01);
    booster.position.x = side * .031;
    return booster;
  });
  const target = new T.Mesh(sphere, new T.MeshStandardMaterial());
  const trail = new T.Mesh(new T.BufferGeometry(), new T.MeshBasicMaterial());
  const reference = new T.Line(new T.BufferGeometry(), new T.LineDashedMaterial({
    color: 0xffffff, transparent: true, opacity: .7, dashSize: .032, gapSize: .022
  }));
  system.add(rocket, target, trail, reference);
  let curve, zoom, progress, width, height, arrival;

  function prepare(site, mission, speed, model = 0) {
    rocket.children[0].material.color.set(["#566681", "#f6fcff", "#f6fcff", "#ed7938"][model]);
    rocket.scale.set(1.45 + model * .16, 1.5 + model * .16, 1.45 + model * .16);
    for (const booster of boosters) booster.visible = model >= 2;
    const radial = normal(site);
    const east = up.clone().cross(radial).normalize();
    const north = radial.clone().cross(east);
    const tangent = site.code === "NO" ? north : east;
    const basis = new T.Matrix4().makeBasis(tangent, radial.clone().cross(tangent), radial);
    system.quaternion.setFromRotationMatrix(basis).invert();
    system.rotateOnWorldAxis(up, -.38);
    // View the flight plane obliquely so the arc is visible in projection.
    system.rotateOnWorldAxis(new T.Vector3(1, 0, 0), -.58);
    system.rotateOnWorldAxis(forward, .40);
    zoom = mission.reach ? 1 : 1.18;
    // Rise above the surface before turning downrange. Orbit levels off;
    // transfer paths continue outward. Distances are compressed for display.
    const path = Array.from({ length: 101 }, (_, i) => {
      const u = i / 100;
      const angle = (mission.reach ? 1.33 : 1.86) * u * u;
      const radius = 1.012 + .16 * (1 - (1 - u) ** 4) + mission.reach * u ** 3;
      return radial.clone().multiplyScalar(radius * Math.cos(angle))
        .addScaledVector(tangent, radius * Math.sin(angle));
    });
    reference.visible = speed > 0;
    if (reference.visible) {
      reference.geometry.dispose();
      reference.geometry = new T.BufferGeometry().setFromPoints(path);
      reference.computeLineDistances();
      const crosswind = radial.clone().cross(tangent);
      path.forEach((point, i) => point.addScaledVector(crosswind, .15 * drift(i / 100, speed)));
    }
    curve = new T.CatmullRomCurve3(path);
    trail.geometry.dispose();
    trail.geometry = new T.TubeGeometry(curve, 160, .006, 6, false);
    trail.material.color.set(mission.color);
    target.visible = !!mission.reach;
    target.position.copy(path.at(-1));
    target.scale.setScalar(mission === missions.mars ? .112 : .085);
    // Stop at the visible edge of the destination, allowing room for the nose.
    arrival = 1;
    if (target.visible) {
      const end = target.position.clone().applyQuaternion(system.quaternion);
      while (arrival > .5) {
        const p = curve.getPointAt(arrival).applyQuaternion(system.quaternion);
        if (Math.hypot(end.x - p.x, end.y - p.y) >= target.scale.x + .14) break;
        arrival -= .005;
      }
    }
    target.material.color.set(mission.color);
    for (const marker of markers) marker.button.setAttribute("aria-pressed", marker.site === site);
    draw(0);
  }

  function draw(value) {
    progress = value;
    if (!curve || !stage.clientWidth || !stage.clientHeight) return;
    if (width !== stage.clientWidth || height !== stage.clientHeight) {
      width = stage.clientWidth;
      height = stage.clientHeight;
      renderer.setSize(width, height, false);
    }
    const scale = 1.52 / zoom;
    camera.right = scale * Math.max(1, width / height);
    camera.top = scale * Math.max(1, height / width);
    camera.left = -camera.right;
    camera.bottom = -camera.top;
    camera.updateProjectionMatrix();
    const distance = arrival * value * value * (1.7 - .7 * value);
    trail.geometry.setDrawRange(0, Math.floor(160 * distance) * 36);
    rocket.visible = value > 0;
    rocket.position.copy(curve.getPointAt(distance));
    rocket.quaternion.setFromUnitVectors(up, curve.getTangentAt(distance));
    flame.visible = value < 1;
    flame.scale.y = 1 + .18 * Math.sin(value * 220);
    renderer.render(scene, camera);
    for (const { button, position } of markers) {
      const p = position.clone().applyQuaternion(system.quaternion);
      button.hidden = p.z < .04 || (progress > 0 && progress < 1);
      button.style.left = (50 + 50 * p.x / camera.right) + "%";
      button.style.top = (50 - 50 * p.y / camera.top) + "%";
    }
  }

  let drag;
  canvas.addEventListener("pointerdown", e => {
    if (!e.isPrimary || e.button !== 0) return;
    canvas.setPointerCapture(e.pointerId);
    drag = e;
  });
  canvas.addEventListener("pointermove", e => {
    if (!drag || drag.pointerId !== e.pointerId) return;
    system.rotateOnWorldAxis(up, (e.clientX - drag.clientX) * .008);
    system.rotateOnWorldAxis(new T.Vector3(1, 0, 0), (e.clientY - drag.clientY) * .008);
    drag = e;
    draw(progress);
  });
  canvas.addEventListener("lostpointercapture", () => { drag = null; });
  canvas.addEventListener("wheel", e => {
    e.preventDefault();
    zoom = Math.min(3, Math.max(.65, zoom * Math.exp(-e.deltaY * .001)));
    draw(progress);
  }, { passive: false });
  return { prepare, draw };
}

function diagram(stage) {
  const canvas = document.createElement("canvas");
  stage.append(canvas);
  const ctx = canvas.getContext("2d");
  let mission, site, speed;
  function draw(progress) {
    canvas.width = stage.clientWidth * 2;
    canvas.height = stage.clientHeight * 2;
    const size = Math.min(canvas.width, canvas.height) / 460;
    ctx.translate(canvas.width / 2, canvas.height / 2);
    ctx.scale(size, size);
    function disk(x, y, r, color) {
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.arc(x, y, r, 0, Math.PI * 2);
      ctx.fill();
    }
    disk(-62, 100, 125, "#195999");
    const angle = -Math.PI / 2 - site.lat * radians * .48;
    const arrival = mission.reach ? .95 : 1;
    function point(u, wind = speed) {
      const a = angle + u * u * 1.36;
      const r = 125 + 38 * (1 - (1 - u) ** 4) + mission.reach * 115 * u ** 3;
      const offset = 23 * drift(u, wind);
      return [-62 + r * Math.cos(a) + offset, 100 + r * Math.sin(a) - offset * .42];
    }
    disk(...point(0), 5, "#ffbd56");
    ctx.fillStyle = "#fff";
    ctx.font = "14px system-ui";
    ctx.textAlign = "center";
    ctx.fillText(site.name, -62, 81);
    if (mission.reach) disk(...point(1), 11, mission.color);
    if (speed) {
      ctx.strokeStyle = "#ffffffb3";
      ctx.setLineDash([5, 4]);
      ctx.beginPath();
      for (let i = 0; i <= 100; i++) ctx.lineTo(...point(i / 100, 0));
      ctx.stroke();
      ctx.setLineDash([]);
    }
    ctx.strokeStyle = mission.color;
    ctx.lineWidth = 3;
    ctx.beginPath();
    for (let i = 0; i <= 100; i++) ctx.lineTo(...point(arrival * progress * i / 100));
    ctx.stroke();
    if (progress) {
      const [x, y] = point(arrival * progress);
      const [dx, dy] = point(arrival * progress + .001);
      ctx.translate(x, y);
      ctx.scale(1.45, 1.45);
      ctx.rotate(Math.atan2(dy - y, dx - x));
      ctx.beginPath();
      ctx.moveTo(11, 0);
      ctx.lineTo(-8, -6);
      ctx.lineTo(-4, 0);
      ctx.lineTo(-8, 6);
      ctx.fill();
    }
  }
  return { prepare(s, m, wind) { site = s; mission = m; speed = wind; draw(0); }, draw };
}
