"use strict";

const byId = (id) => document.getElementById(id);
const form = byId("site-form");
const auditButton = byId("audit-button");
const labels = {ok: "Goed", warning: "Aandacht", error: "Fout", info: "Info", unknown: "Onbekend"};
const securityLabels = {
  ingress_access: "Toegang via Home Assistant",
  direct_access: "Toegang buiten Ingress afgeschermd",
  json_only: "JSON vereist voor wijzigingen",
  security_database_permissions: "Bestandsrechten van de database",
};

let sites = [];
let selectedId;
let auditRunning = false;

function el(tag, value, className) {
  const node = document.createElement(tag);
  node.textContent = value;
  if (className) node.className = className;
  return node;
}

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: {"Content-Type": "application/json", "X-HA-SEO": "1"},
    body: JSON.stringify(body),
  };
  const response = await fetch("./api/" + path, options);
  if (!response.headers.get("content-type")?.includes("application/json")) {
    throw new Error("De app is tijdelijk niet bereikbaar. Open HA SEO opnieuw vanuit Home Assistant.");
  }
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Het verzoek is mislukt.");
  return data;
}

function notify(message, failed = false) {
  const notice = byId("notice");
  notice.textContent = message;
  notice.classList.toggle("error", failed);
}

function checkRow(title, status, detail = "") {
  const row = el("li", "", "check-row");
  const description = el("div", "");
  description.append(el("strong", title));
  if (detail) description.append(el("p", detail, "muted"));
  row.append(description, el("span", labels[status], "status " + status));
  return row;
}

function render() {
  const list = byId("site-list");
  list.replaceChildren();
  if (!sites.length) list.append(el("li", "Je hebt nog geen sites toegevoegd.", "muted"));
  for (const site of sites) {
    const button = el("button", "");
    button.type = "button";
    button.append(el("strong", site.name), el("span", new URL(site.url).hostname, "muted"));
    button.setAttribute("aria-pressed", String(site.id === selectedId));
    button.onclick = () => {
      selectedId = site.id;
      render();
      list.querySelector('[aria-pressed="true"]').focus();
    };
    const item = el("li", "");
    item.append(button);
    list.append(item);
  }

  const site = sites.find((item) => item.id === selectedId);
  auditButton.disabled = !site || auditRunning;
  auditButton.textContent = auditRunning ? "SEO-check loopt…" : "Start SEO-check";
  byId("audit-url").textContent = site?.url || "";
  const result = byId("audit-result");
  result.replaceChildren();
  if (!site?.report) {
    result.append(el("p", site ? "Voor deze pagina is nog geen audit uitgevoerd." :
      "Voeg een site toe om de eerste pagina te controleren."));
    return;
  }

  const report = site.report;
  const summary = el("div", "", "summary");
  summary.append(el("strong", report.score === null ? "Onvolledige audit" : report.score + " / 100", "score"));
  const date = new Date(report.checked_at).toLocaleString("nl-NL", {dateStyle: "medium", timeStyle: "short"});
  summary.append(el("span", "Laatste check · " + date, "muted"));
  result.append(summary);
  if (report.final_url && report.final_url !== site.url) {
    result.append(el("p", "Eind-URL · " + report.final_url, "muted"));
  }
  if (report.score !== null) {
    result.append(el("p", "De score geeft het aandeel geslaagde controles op deze pagina weer.", "muted"));
  }
  const checks = el("ul", "");
  for (const check of report.checks) checks.append(checkRow(check.title, check.status, check.detail));
  result.append(checks);
}

async function refresh(preferredId = selectedId) {
  ({sites} = await api("sites"));
  selectedId = sites.find((site) => site.id === preferredId)?.id ?? sites[0]?.id;
  render();
}

form.onsubmit = async (event) => {
  event.preventDefault();
  const submit = form.querySelector('button[type="submit"]');
  submit.disabled = true;
  try {
    const data = await api("sites", Object.fromEntries(new FormData(form)));
    form.reset();
    await refresh(data.id);
    notify("Site opgeslagen.");
  } catch (error) {
    notify(error.message, true);
  } finally {
    submit.disabled = false;
  }
};

auditButton.onclick = async () => {
  const id = selectedId;
  auditRunning = true;
  notify("De pagina wordt gecontroleerd.");
  render();
  try {
    const report = await api("audits", {site_id: id});
    const site = sites.find((item) => item.id === id);
    if (site) site.report = report;
    notify(report.status === "complete" ? "SEO-check afgerond." : "SEO-check onvolledig. Bekijk de controle voor details.");
  } catch (error) {
    notify(error.message, true);
  } finally {
    auditRunning = false;
    render();
  }
};

async function showSection(security) {
  byId("overview").hidden = security;
  byId("security").hidden = !security;
  byId("overview-nav").setAttribute("aria-pressed", String(!security));
  byId("security-nav").setAttribute("aria-pressed", String(security));
  if (!security) return;

  const summary = byId("security-summary");
  const list = byId("security-checks");
  const download = byId("security-export");
  summary.textContent = "Diagnose laden…";
  list.replaceChildren();
  download.hidden = true;
  try {
    const report = await api("security");
    summary.textContent = report.completeness.cves ? "Ook kwetsbaarhedenscan beschikbaar." :
      "Lokale beveiligingscontroles · kwetsbaarhedenscan nog niet beschikbaar.";
    for (const check of report.local_checks || []) {
      list.append(checkRow(securityLabels[check.key] || check.key, check.status));
    }
    download.hidden = false;
  } catch (error) {
    summary.textContent = error.message;
  }
}

byId("overview-nav").onclick = () => showSection(false);
byId("security-nav").onclick = () => showSection(true);
refresh().catch((error) => notify(error.message, true));
