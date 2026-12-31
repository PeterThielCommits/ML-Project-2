"use strict";

const byId = (id) => document.getElementById(id);
const money = new Intl.NumberFormat("en-GB", { style: "currency", currency: "GBP", maximumFractionDigits: 0 });
const number = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 0 });
const dateFormat = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const shortDate = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
const date = (value, format = dateFormat) => format.format(new Date(value));
const percent = (value) => value === null ? "—" : (value * 100).toFixed(1) + "%";
const labels = { naive: "Tuned seasonal naive", ml: "Machine learning" };
const canvas = byId("weekly");
let snapshot;
let decision = "inventory";
let expanded = false;

function element(tag, value) {
  const node = document.createElement(tag);
  node.textContent = value;
  return node;
}

function row(items, cell = "td") {
  const tr = document.createElement("tr");
  for (const item of items) {
    const value = element(cell, item);
    if (cell === "th") value.scope = "col";
    tr.append(value);
  }
  return tr;
}

function draw() {
  if (!snapshot || !canvas.clientWidth) return;
  const weeks = snapshot[decision].weekly_cost;
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  const ratio = window.devicePixelRatio || 1;
  canvas.width = width * ratio;
  canvas.height = height * ratio;
  const context = canvas.getContext("2d");
  context.scale(ratio, ratio);
  const left = 49, right = width - 12, top = 12, bottom = height - 28;
  const maxValue = Math.max(1, ...weeks.flatMap(({ naive, ml }) => [naive, ml]));
  const x = (i) => left + (right - left) * i / Math.max(1, weeks.length - 1);
  const y = (value) => bottom - (bottom - top) * value / maxValue;
  context.font = "11px system-ui";
  context.fillStyle = "#4f625a";
  context.textAlign = "right";
  for (let tick = 0; tick <= 4; tick++) {
    const value = maxValue * tick / 4;
    const lineY = y(value);
    context.strokeStyle = "#dce3da";
    context.lineWidth = 1;
    context.beginPath();
    context.moveTo(left, lineY);
    context.lineTo(right, lineY);
    context.stroke();
    context.fillText(value >= 1000 ? "£" + (value / 1000).toFixed(1) + "k" : money.format(value), left - 5, lineY + 4);
  }
  for (const [key, color, dash] of [["naive", "#215e47", []], ["ml", "#a2452a", [5, 4]]]) {
    context.strokeStyle = color;
    context.lineWidth = 2.5;
    context.setLineDash(dash);
    context.beginPath();
    weeks.forEach((week, i) => i ? context.lineTo(x(i), y(week[key])) : context.moveTo(x(i), y(week[key])));
    context.stroke();
  }
  context.textAlign = "center";
  for (const i of new Set([0, Math.floor((weeks.length - 1) / 2), weeks.length - 1])) {
    context.fillText(date(weeks[i].week, shortDate), Math.min(right - 11, x(i)), height - 7);
  }
}

function renderSensitivity() {
  const scenario = snapshot[decision].sensitivity[Number(byId("price").value)];
  const delta = scenario.naive - scenario.ml;
  const multiplier = scenario.shortage_multiplier.toFixed(2) + "×";
  byId("price-label").textContent = multiplier;
  byId("price").setAttribute("aria-valuetext", multiplier);
  byId("scenario-naive").textContent = money.format(scenario.naive);
  byId("scenario-ml").textContent = money.format(scenario.ml);
  byId("scenario-result").textContent = Math.abs(delta) < 0.5
    ? "The policies have the same cost."
    : (delta > 0 ? "ML" : "Tuned naive") + " costs " + money.format(Math.abs(delta)) + " less.";
}

function renderPlan() {
  const inventory = decision === "inventory";
  const search = byId("search").value.trim().toUpperCase();
  const records = snapshot[decision].plan;
  const filtered = inventory
    ? [...records].sort((a, b) => b.target_units - a.target_units).filter((item) => item.sku.includes(search))
    : records;
  const shown = expanded ? filtered : filtered.slice(0, 10);
  byId("search-wrapper").hidden = !inventory;
  byId("plan-type").textContent = inventory ? "SKU stock targets" : "Picking shifts by day";
  byId("plan-note").textContent = inventory
    ? "Subtract current on-hand from the stock target before ordering."
    : "Regular capacity uses " + snapshot.economics.units_per_shift + " units per shift.";
  byId("plan-head").replaceChildren(row(
    inventory ? ["SKU", "Forecast", "80% band", "Stock target"] : ["Day", "Forecast", "80% band", "Shifts", "Regular capacity"], "th"
  ));
  byId("plan-body").replaceChildren(...shown.map((item) => {
    const values = [
      inventory ? item.sku : date(item.date, shortDate),
      number.format(item.forecast),
      number.format(item.lower) + "–" + number.format(item.upper),
    ];
    values.push(...(inventory ? [number.format(item.target_units)] : [item.regular_shifts, number.format(item.regular_capacity)]));
    return row(values);
  }));
  byId("expand").hidden = filtered.length <= 10;
  byId("expand").setAttribute("aria-expanded", String(expanded));
  byId("expand").textContent = expanded ? "Show first 10 SKUs" : "Show all " + filtered.length + " SKUs";
  byId("empty").hidden = filtered.length !== 0;
}

function render() {
  const data = snapshot[decision];
  const selected = data.selected_model;
  const naive = data.holdout.naive;
  const ml = data.holdout.ml;
  const raw = data.holdout.raw_naive;
  const difference = (ml.service - naive.service) * 100;
  const relative = raw.cost > 0 ? (raw.cost - naive.cost) / raw.cost : null;
  const interval = data.ml_savings_pct_interval;
  const savings = data.ml_savings_pct;
  const metrics = [
    ["Tuned naive operating cost", money.format(naive.cost), percent(relative) + " lower than raw naive"],
    ["ML operating cost", money.format(ml.cost), savings === null ? "Relative savings unavailable" : savings.toFixed(1) + "% savings vs tuned naive"],
    [decision === "inventory" ? "Unit fill rate" : "Regular capacity coverage",
      percent(data.holdout[selected].service), "ML vs tuned naive " + (difference >= 0 ? "+" : "") + difference.toFixed(1) + " pp"],
  ];
  byId("metrics").replaceChildren(...metrics.map(([name, value, context]) => {
    const section = document.createElement("div");
    section.className = "metric";
    section.append(element("span", name), element("strong", value), element("small", context));
    return section;
  }));
  const held = data.holdout_passed_selection_gates ? "ML met both gates in the holdout." : "ML missed at least one holdout gate.";
  const band = interval ? " Estimated ML savings interval " + interval[0].toFixed(1) + "% to " + interval[1].toFixed(1) + "%." : "";
  byId("selection").textContent = labels[selected] + " selected on validation. " + held + band;
  byId("plan-model").textContent = labels[selected] + " · " + date(snapshot.issue, shortDate);
  byId("weeks").replaceChildren(...data.weekly_cost.map((week) => row(
    [date(week.week), money.format(week.naive), money.format(week.ml)]
  )));
  renderSensitivity();
  renderPlan();
  draw();
}

for (const name of ["inventory", "staffing"]) {
  byId(name).addEventListener("click", () => {
    decision = name;
    expanded = false;
    byId("inventory").setAttribute("aria-pressed", String(name === "inventory"));
    byId("staffing").setAttribute("aria-pressed", String(name === "staffing"));
    byId("price").value = 2;
    render();
  });
}
byId("price").addEventListener("input", renderSensitivity);
byId("search").addEventListener("input", renderPlan);
byId("expand").addEventListener("click", () => {
  expanded = !expanded;
  renderPlan();
});
new ResizeObserver(draw).observe(canvas);

async function load() {
  try {
    const response = await fetch("/api/v1/snapshot");
    if (!response.ok) throw new Error("snapshot unavailable");
    snapshot = await response.json();
    byId("source").textContent = snapshot.source + " · " + snapshot.assortment_size + " SKUs";
    byId("issue").textContent = date(snapshot.issue);
    byId("holdout").textContent = date(snapshot.windows.holdout.first_monday, shortDate)
      + " – " + date(snapshot.windows.holdout.last_sunday);
    byId("snapshot-file").textContent = snapshot.run_id.slice(0, 12) + " · JSON";
    byId("research").hidden = false;
    render();
  } catch {
    byId("source").textContent = "Snapshot unavailable";
    byId("error").textContent = "Publish and activate a batch snapshot to load research results.";
    byId("error").hidden = false;
  }
}
load();
