import { t, currentLanguage } from "./i18n.js";

const rockets = [
  ["Electron", "Rocket Lab", 18, [300, 0, 0], "#72e7ff"],
  ["Falcon 9", "SpaceX", 70, [20000, 4000, 3000], "#8d9fff"],
  ["Falcon Heavy", "SpaceX", 70, [60000, 20000, 15000], "#ffca62"],
  ["SLS Block 1", "NASA", 98, [90000, 27000, 17000], "#ff9561"]
];
const loads = [50, 3000, 1000, 10000];
const goals = [
  { cargo: 0, extra: 0, reserve: 0, limit: 60 },
  { cargo: 3, extra: 2000, reserve: 3, limit: 84 },
  { cargo: 2, extra: 500, reserve: 10, limit: 90 }
];
const destinations = ["earth", "lunar", "mars"];
const $ = id => document.getElementById(id);
const number = n => n.toLocaleString(currentLanguage);

// Illustrative game thresholds. No real propellant quantities or flight planning.
export function checkBuild(model, destination, mass, fuel) {
  const capacity = rockets[model][3][destination];
  const minimum = capacity ? Math.ceil(45 + destination * 5 + 45 * mass / capacity) : Infinity;
  return { capacity, minimum, ready: mass <= capacity && fuel >= minimum };
}

function illustration(i) {
  const body = ["#344265","#eef6ff","#eef6ff","#ed7938"][i];
  const booster = '<path d="M-5 72V31L0 19L5 31V72Z" fill="#dce8f8"/><path d="M-5 41H5M-5 67H5" stroke="#263954" stroke-width="4"/><path d="M-3 72L-5 79H5L3 72" fill="#91acc5"/>';
  return `<svg viewBox="-42 0 84 90" aria-hidden="true">
    <circle cy="45" r="34" fill="none" stroke="currentColor" opacity=".18"/>
    <path d="M-37 45H37M0 5V85" stroke="currentColor" opacity=".24" stroke-dasharray="2 5"/>
    <g transform="translate(0 ${i ? 0 : 13}) scale(${i ? 1 : .75})">
    <path d="M-7 73V26H7V73Z" fill="${body}"/>
    <path d="M-7 26Q-11 13 0 3Q11 13 7 26Z" fill="#fff"/>
    <path d="M-7 31H7M-7 68H7" stroke="#152945" stroke-width="5"/>
    <path d="M-5 73L-8 80H8L5 73" fill="#98abc5"/>
    <path d="M-4 81L0 90L4 81" fill="#ffb951"/>
    <path d="M-4 39V61" stroke="#ffffff" opacity=".5" stroke-width="2"/>
    ${i>1 ? [-13,13].map(x=>`<g transform="translate(${x} 3)">${booster}</g>`).join("") : ""}
    </g></svg>`;
}

export function createHangar(onChange) {
  let model = 0, destination = 0;
  const wins = new Set();
  const mass = $("mass"), fuel = $("fuel"), cargo = $("cargo");
  // JPL mean radii in km. Keep one common diameter scale across screen sizes.
  const radii = [6371.0084, 3389.50, 1737.4];
  const bodies = radii.map((radius,i) => {
    const body = document.createElement("div");
    body.innerHTML = '<div><i></i></div><b></b><small></small>';
    body.querySelector("i").style.width = 100 * radius / radii[0] + "%";
    $("bodies").append(body);
    return body;
  });
  const tip = $("explain");
  let anchor, pinned;
  function hide() {
    anchor?.removeAttribute("aria-describedby");
    anchor = pinned = null;
    tip.hidden = true;
  }
  function explain(button) {
    const goal = goals[destination];
    const base = loads[goal.cargo];
    const index = +button.dataset.guide;
    const {minimum,capacity} = result();
    const values = { base:number(base), extra:number(goal.extra), total:number(base+goal.extra),
      reserve:goal.reserve, limit:goal.limit, cargo:t("load"+goal.cargo) };
    const key = ["cargoHelp","massHelp"+destination,"shipHelp","reserveHelp","budgetHelp"][index];
    tip.textContent = t(key,values);
    if (index === 1 && goal.extra) {
      const sum = document.createElement("strong");
      sum.textContent = values.base + " + " + values.extra + " = " + values.total + " kg";
      tip.prepend(sum);
    }
    if (index === 3 && capacity >= +mass.value) {
      tip.textContent += " " + minimum + "% + " + goal.reserve + "% = " + (minimum+goal.reserve) + "%";
    }
    anchor?.removeAttribute("aria-describedby");
    anchor = button;
    button.setAttribute("aria-describedby","explain");
    tip.hidden = false;
    const box = button.getBoundingClientRect();
    tip.style.left = Math.max(10, Math.min(box.left, innerWidth-tip.offsetWidth-10))+"px";
    tip.style.top = (box.bottom+tip.offsetHeight+12 < innerHeight ? box.bottom+8 : Math.max(8,box.top-tip.offsetHeight-8))+"px";
  }
  function bindHelp(button) {
    button.type = "button";
    button.onpointerenter = e => { if (!pinned && e.pointerType === "mouse") explain(button); };
    button.onpointerleave = () => { if (!pinned && anchor === button) hide(); };
    button.onfocus = () => explain(button);
    button.onblur = () => { if (anchor === button) hide(); };
    button.onclick = () => {
      if (pinned === button) return hide();
      pinned = button;
      explain(button);
    };
  }
  const badges = Array.from({length:5}, (_,i) => {
    const button = document.createElement("button");
    button.dataset.guide = i;
    $("objectives").append(button);
    return button;
  });
  document.querySelectorAll("[data-guide]").forEach(bindHelp);
  document.addEventListener("pointerdown",e => { if (!e.target.closest("[data-guide]")) hide(); });
  document.addEventListener("keydown",e => { if (e.key === "Escape") hide(); });
  function reposition() {
    if (!anchor) return;
    const box = anchor.getBoundingClientRect();
    if (box.bottom < 0 || box.top > innerHeight || !box.width) hide();
    else explain(anchor);
  }
  window.addEventListener("scroll",reposition,{passive:true});
  window.addEventListener("resize",reposition);
  const cards = rockets.map(([name, , , , color], i) => {
    const button = document.createElement("button");
    button.type = "button";
    button.style.setProperty("--paint", color);
    button.innerHTML = illustration(i) + "<b>" + name + "</b><small></small>";
    button.onclick = () => { model = i; onChange(); };
    $("fleet").append(button);
    return button;
  });
  const result = () => checkBuild(model, destination, mass.valueAsNumber, fuel.valueAsNumber);
  function tasks() {
    const goal = goals[destination];
    const base = loads[goal.cargo];
    const target = base + goal.extra;
    const smallest = rockets.findIndex(r => r[3][destination] >= target);
    return [
      [+cargo.value === goal.cargo, t("load"+goal.cargo)],
      [+mass.value === target, number(base) + (goal.extra ? " + " + number(goal.extra) : "") + " kg"],
      [model === smallest, t("smallestShip")],
      [+fuel.value >= result().minimum + goal.reserve, t("fuel") + " ≥ " + t("flightMin") + (goal.reserve ? " + " + goal.reserve + "%" : "")],
      [+fuel.value <= goal.limit, t("fuel") + " ≤ " + goal.limit + "%"]
    ];
  }
  const matches = () => tasks().every(([pass]) => pass);
  let earned = false;
  function rewardText() {
    if (earned) return t("won");
    if (wins.has(destination)) return t("collected");
    return t("starGoal") + " → " + tasks().filter(([pass]) => !pass).map(([,s]) => s).join(" · ");
  }
  function adjustScale(value) {
    // Keep an oversized load visible when switching to a smaller vehicle.
    mass.max = model === 0 && value <= 1000 ? 1000 : 30000;
    mass.value = value;
  }
  cargo.onchange = () => { adjustScale(loads[+cargo.value]); onChange(); };
  mass.onchange = () => adjustScale(+mass.value);
  fuel.oninput = mass.oninput = onChange;

  function render(flying) {
    if (!mass.matches(":active")) adjustScale(+mass.value);
    const { capacity, minimum, ready } = result();
    const [name, maker, height] = rockets[model];
    $("kit").disabled = flying;
    if (!cargo.options.length) loads.forEach((_, i) => cargo.add(new Option("", i)));
    loads.forEach((kg,i) => cargo.options[i].text = t("load"+i) + " · " + number(kg) + " kg");
    cards.forEach((card,i) => {
      card.setAttribute("aria-pressed", i === model);
      const cap = rockets[i][3][destination];
      card.querySelector("small").textContent = cap ? "≤ " + number(cap) + " kg" : "—";
    });
    $("kg").value = number(+mass.value) + " kg";
    $("pct").value = fuel.value + "%";
    $("spec").textContent = [name, maker, height+" m", model===3 ? t("hydrogen") : "RP-1 + LOX"].join(" · ");
    $("purpose").textContent = t("why"+model);
    $("craft").textContent = [name,t("load"+cargo.value),$("kg").value,$("pct").value].join(" · ");
    $("quest").textContent = (wins.has(destination) ? "★ " : "☆ ") +
      "0" + (destination+1) + " · " + t(destinations[destination]) + " — " + t("task"+destination);
    bodies.forEach((body,i) => {
      body.querySelector("b").textContent = t("body"+i);
      body.querySelector("small").textContent = number(Math.round(2*radii[i])) + " km";
    });
    document.querySelectorAll(".helpRow button").forEach((btn,i) =>
      btn.setAttribute("aria-label",t(["cargo","mass","fuel"][i])+"?"));
    tasks().forEach(([pass,label],i) => {
      const item = badges[i];
      item.classList.toggle("met", pass);
      item.textContent = (pass ? "✓ " : "○ ") + label + "  ⓘ";
    });
    $("stars").textContent = "★ ".repeat(wins.size) + "☆ ".repeat(3-wins.size) + wins.size + "/3";
    const next = rockets.find(r => r[3][destination] >= +mass.value);
    const advice = !capacity ? t("wrongOrbit")
      : +mass.value > capacity ? t("over", { kg:number(+mass.value-capacity) })
      : t("flightMin") + " · " + minimum + "%";
    const text = advice + (capacity >= +mass.value ? "" : next ? " " + t(capacity ? "tryShip" : "switchShip",{ship:next[0]}) : " " + t("lighter"));
    $("advice").textContent = (ready ? "✓ " : "⚠ ") + text;
    $("advice").classList.toggle("blocked", !ready);
    $("preflight").textContent = ready ? (wins.has(destination) ? "★ " + t("collected")
      : matches() ? "★ " + t("packed") : "◇ " + rewardText()) : "NO-GO · " + text;
    $("preflight").classList.toggle("blocked", !ready);
  }
  return {
    render, ready: () => result().ready, model: () => model,
    setMission(id) {
      const next = destinations.indexOf(id);
      if (next === destination) return;
      destination = next;
      earned = false;
    },
    start() { earned = false; },
    finish() {
      earned = matches() && !wins.has(destination);
      if (earned) wins.add(destination);
      const dialog = $("victory");
      const complete = earned && wins.size === 3;
      $("graduation").hidden = !complete;
      dialog.classList.toggle("complete", complete);
      dialog.querySelector(".prize").textContent = complete ? "\u2605\u2605\u2605" : earned ? "★" : "✓";
      $("arrival").textContent = t(destinations[destination]);
      $("reward").textContent = rewardText();
      $("flightReceipt").textContent = $("craft").textContent;
      $("tally").textContent = "★ ".repeat(wins.size) + "☆ ".repeat(3-wins.size) + wins.size + "/3";
      $("burst").replaceChildren(...Array.from({ length: 42 }, (_, i) => {
        const piece = document.createElement("i");
        piece.style.setProperty("--angle", (i * 137.5) + "deg");
        piece.style.setProperty("--radius", (102 + i % 9 * 21) + "px");
        piece.style.animationDelay = (190 + i % 7 * 53) + "ms";
        return piece;
      }));
      dialog.showModal();
    },
    summary() { return rewardText() + " · " + $("craft").textContent; }
  };
}
