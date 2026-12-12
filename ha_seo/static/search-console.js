"use strict";

const gsc = {
  connect: byId("gsc-connect"),
  file: byId("gsc-file"),
  disconnect: byId("gsc-disconnect"),
  controls: byId("gsc-controls"),
  properties: byId("gsc-properties"),
  sync: byId("gsc-sync"),
  property: byId("gsc-property"),
  days: byId("gsc-days"),
  status: byId("gsc-status"),
  result: byId("gsc-result"),
};

let gscGeneration = 0;
let gscReport = null;
let gscBusy = false;
let gscView = "queries";

const gscMetrics = [
  ["clicks", "Klikken"], ["impressions", "Vertoningen"], ["ctr", "CTR"], ["position", "Gemiddelde positie"],
];
const gscDimensions = [["queries", "Zoekopdrachten", "Zoekopdracht"], ["pages", "Pagina's", "Pagina"],
  ["daily", "Per dag", "Datum"]];
const percentFormat = new Intl.NumberFormat("nl-NL", {style: "percent", maximumFractionDigits: 2});

function gscValue(key, value) {
  if (value == null) return "—";
  return key === "ctr" ? percentFormat.format(value) : numberFormat.format(value);
}

function gscChart(report) {
  const section = el("section", "", "audit-section gsc-chart");
  const heading = el("h3", "Verloop per dag");
  const metric = select(gscMetrics, "Meting in grafiek");
  const canvas = el("canvas", "");
  canvas.width = 720;
  canvas.height = 190;
  canvas.setAttribute("role", "img");
  section.append(heading, metric, canvas);
  const context = canvas.getContext("2d");
  if (!context) return section;
  const start = Date.parse(report.start);
  const end = Date.parse(report.end);

  function draw() {
    const key = metric.value;
    const label = metric.selectedOptions[0].textContent;
    canvas.setAttribute("aria-label", label + " per dag. Zie ook de tabel Per dag.");
    const points = report.daily.filter((row) => row[key] != null);
    const colors = getComputedStyle(document.documentElement);
    const max = Math.max(0, ...points.map((row) => row[key]));
    const position = key === "position";
    const low = position ? 1 : 0;
    const high = Math.max(low + (key === "ctr" ? .0001 : 1), max);
    context.clearRect(0, 0, canvas.width, canvas.height);
    context.font = "13px system-ui";
    context.fillStyle = colors.getPropertyValue("--quiet").trim();
    context.strokeStyle = colors.getPropertyValue("--line").trim();
    for (const [y, value] of [[15, position ? low : high], [156, position ? high : low]]) {
      context.fillText(gscValue(key, value), 2, y + 4);
      context.beginPath();
      context.moveTo(73, y);
      context.lineTo(708, y);
      context.stroke();
    }
    context.fillText(report.start, 73, 179);
    context.textAlign = "right";
    context.fillText(report.end, 708, 179);
    context.textAlign = "left";
    context.strokeStyle = context.fillStyle = colors.getPropertyValue("--accent").trim();
    context.lineWidth = 2;
    context.beginPath();
    const plot = points.map((row) => {
      const day = Date.parse(row.label);
      const ratio = (row[key] - low) / (high - low);
      return {day, x: 73 + 635 * (day - start) / (end - start),
        y: 15 + 141 * (position ? ratio : 1 - ratio)};
    });
    let previousDay = -Infinity;
    for (const {day, x, y} of plot) {
      if (day - previousDay === 86400000) context.lineTo(x, y);
      else context.moveTo(x, y);
      previousDay = day;
    }
    context.stroke();
    for (const {x, y} of plot) {
      context.beginPath();
      context.arc(x, y, 2.5, 0, 2 * Math.PI);
      context.fill();
    }
    context.lineWidth = 1;
  }
  metric.onchange = draw;
  draw();
  return section;
}

function renderGscReport(report) {
  gscReport = report;
  gsc.result.replaceChildren();
  if (!report) return;

  gsc.result.append(el("p", report.property + " · " + report.start + " t/m " + report.end +
    " · Opgehaald op " + dateLabel(report.synced_at), "muted"));
  if (!report.totals) {
    gsc.result.append(el("p", "Google heeft voor deze periode nog geen gegevens teruggegeven."));
    return;
  }
  const metrics = el("div", "", "audit-cards");
  for (const [key, label] of gscMetrics) {
    const card = el("div", "", "audit-stat");
    card.append(el("span", label, "muted"), el("strong", gscValue(key, report.totals[key])));
    metrics.append(card);
  }
  gsc.result.append(metrics);
  if (report.daily.length) gsc.result.append(gscChart(report));

  const filters = el("div", "", "report-filters");
  const content = el("div", "");
  gsc.result.append(filters, content);

  function showRows() {
    content.replaceChildren();
    const [dimension, title, firstColumn] = gscDimensions.find(([key]) => key === gscView);
    for (const button of filters.children) {
      button.setAttribute("aria-pressed", String(button.dataset.dimension === dimension));
    }
    const rows = report[dimension];
    if (!rows.length) {
      content.append(el("p", "Geen gegevens voor dit onderdeel.", "muted"));
      return;
    }
    const wrapper = el("div", "", "data-table");
    const table = el("table", "");
    const headings = table.createTHead().insertRow();
    for (const label of [firstColumn, ...gscMetrics.map(([, label]) => label)]) {
      const cell = el("th", label);
      cell.scope = "col";
      headings.append(cell);
    }
    const body = table.createTBody();
    for (const row of rows) {
      const tr = body.insertRow();
      const values = [row.label, ...gscMetrics.map(([key]) => gscValue(key, row[key]))];
      for (const value of values) tr.insertCell().textContent = value;
    }
    table.setAttribute("aria-label", title);
    wrapper.append(table);
    if (dimension !== "daily") {
      content.append(el("p", "Tot " + report.row_limit + " rijen, gesorteerd op klikken.", "muted"));
    }
    content.append(wrapper);
  }

  for (const [key, label] of gscDimensions) {
    const button = el("button", label);
    button.type = "button";
    button.dataset.dimension = key;
    button.onclick = () => { gscView = key; showRows(); };
    filters.append(button);
  }
  showRows();
}

function gscStatus(message, error = false) {
  gsc.status.textContent = message;
  gsc.status.classList.toggle("error", error);
}

function setGscBusy(busy) {
  gscBusy = busy;
  for (const button of byId("search-console-panel").querySelectorAll("form button, #gsc-properties, #gsc-disconnect")) {
    button.disabled = busy;
  }
}

async function refreshSearchConsole() {
  const generation = ++gscGeneration;
  const siteId = selectedId;
  byId("gsc-site").textContent = sites.find((site) => site.id === siteId)?.url || "";
  gsc.sync.hidden = gsc.controls.hidden = gsc.connect.hidden = gsc.disconnect.hidden = true;
  renderGscReport(null);
  gscStatus("Rapport laden.");
  try {
    const {connected, report} = await api("search-console?site_id=" + (siteId || 0));
    if (generation !== gscGeneration) return;
    gsc.connect.hidden = connected;
    gsc.disconnect.hidden = !connected;
    gsc.controls.hidden = !connected || !siteId;
    gscStatus(connected && !siteId ? "Voeg eerst een site toe." : "");
    gsc.days.value = String(report?.days || 28);
    renderGscReport(report);
  } catch (error) {
    if (generation === gscGeneration) gscStatus(error.message, true);
  }
}

async function gscAction(action, data, message, done) {
  if (gscBusy) return;
  const generation = gscGeneration;
  setGscBusy(true);
  gscStatus(message);
  try {
    const result = await api("search-console", {action, ...data});
    if (action === "connect" || action === "disconnect") await refreshSearchConsole();
    else if (generation === gscGeneration) done(result);
  } catch (error) {
    if (generation === gscGeneration) gscStatus(error.message, true);
  } finally {
    setGscBusy(false);
  }
}

gsc.connect.onsubmit = async (event) => {
  event.preventDefault();
  const file = gsc.file.files[0];
  if (!file || file.size > 4096) {
    gscStatus("Kies een OAuth JSON-bestand van maximaal 4 KiB.", true);
    return;
  }
  try {
    const credentials = JSON.parse(await file.text());
    gsc.file.value = "";
    await gscAction("connect", {credentials}, "Verbinding met Google controleren.");
  } catch {
    gscStatus("Het bestand bevat geen geldige JSON.", true);
  }
};

gsc.disconnect.onclick = () => {
  if (window.confirm("Dit verwijdert de Google-koppeling en de opgeslagen Search Console-rapporten uit HA SEO. Doorgaan?")) {
    gscAction("disconnect", {}, "Google-account ontkoppelen.");
  }
};

gsc.properties.onclick = () => gscAction("properties", {site_id: selectedId}, "Properties laden.", ({properties}) => {
  gsc.property.replaceChildren();
  for (const property of properties) {
    const option = el("option", property);
    option.value = property;
    gsc.property.append(option);
  }
  if (properties.includes(gscReport?.property)) gsc.property.value = gscReport.property;
  gsc.sync.hidden = !properties.length;
  gscStatus(properties.length ? "" : "Geen toegankelijke Google-property gevonden die bij deze site past.");
});

gsc.sync.onsubmit = (event) => {
  event.preventDefault();
  gscAction("sync", {site_id: selectedId, property: gsc.property.value, days: Number(gsc.days.value)},
    "Zoekprestaties ophalen bij Google.", ({report}) => {
      gscStatus("Rapport bijgewerkt.");
      renderGscReport(report);
    });
};
