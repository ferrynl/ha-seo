"use strict";

const byId = (id) => document.getElementById(id);
const form = byId("site-form");
const auditButton = byId("audit-button");
const siteAuditButton = byId("site-audit-button");
const historySelect = byId("history-select");
const labels = {ok: "Goed", warning: "Aandacht", error: "Fout", info: "Info", unknown: "Onbekend"};
const securityLabels = {
  ingress_access: "Toegang via Home Assistant",
  direct_access: "Toegang buiten Ingress afgeschermd",
  json_only: "JSON vereist voor wijzigingen",
  security_database_permissions: "Bestandsrechten van de database",
};

let sites = [];
const sitePicker = byId("active-site");
const sitePreference = "ha-seo-active-site";
let selectedId;
let preferredSite;
try { preferredSite = Number(localStorage.getItem(sitePreference)); } catch {}

let auditRunning = false;
let selectedReport = null;
let runningSiteId = null;
let historyGeneration = 0;
let historyTimer;

function dateLabel(value) {
  return value ? new Date(value).toLocaleString("nl-NL", {dateStyle: "medium", timeStyle: "short"}) : "Onbekende datum";
}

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
  const site = sites.find((item) => item.id === selectedId);
  auditButton.disabled = siteAuditButton.disabled = !site || auditRunning || site.id === runningSiteId;
  byId("audit-url").textContent = site?.url || "";
  const result = byId("audit-result");
  result.replaceChildren();
  const report = selectedReport || site?.report;
  if (!report) {
    result.append(el("p", site ? "Voor deze pagina is nog geen audit uitgevoerd." :
      "Voeg een site toe onder Instellingen om de eerste pagina te controleren."));
    if (!site) {
      const settings = el("button", "Instellingen openen", "text-button");
      settings.onclick = () => showSection("settings");
      result.append(settings);
    }
    return;
  }

  if (report.kind === "site" && report.rows) {
    renderTechnical(report, result);
    return;
  }
  const summary = el("div", "", "summary");
  summary.append(el("strong", report.score === null ? "Onvolledige audit" : report.score + " / 100", "score"));
  const date = dateLabel(report.checked_at);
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

function addSection(parent, label, rows) {
  if (!rows.length) return;
  const section = el("section", "", "audit-section");
  section.append(el("h3", label));
  const list = el("ul", "");
  list.append(...rows);
  section.append(list);
  parent.append(section);
}

const topicLabels = {crawl: "Crawlbaarheid", content: "On-page SEO", links: "Interne links",
  https: "HTTPS", international: "Internationale SEO", markup: "Gestructureerde data", performance: "HTML-prestaties"};

function select(options, label) {
  const field = el("select", "");
  field.setAttribute("aria-label", label);
  for (const [value, name] of options) {
    const option = el("option", name);
    option.value = value;
    field.append(option);
  }
  return field;
}

function renderIssues(report, parent) {
  if (!report.issue_groups) return;
  const section = el("section", "", "audit-section");
  section.append(el("h3", "Alle aandachtspunten"));
  parent.append(section);
  const filters = el("div", "", "report-filters");
  const severity = select([["", "Alle statussen"], ["error", "Fouten"], ["warning", "Waarschuwingen"],
    ["info", "Meldingen"]], "Ernst");
  const topic = select([["", "Alle thema’s"], ...Object.entries(topicLabels)], "Thema");
  const list = el("ul", "");
  filters.append(severity, topic);
  section.append(filters, list);

  function renderFiltered() {
    list.replaceChildren();
    for (const group of report.issue_groups) {
      if ((severity.value && severity.value !== group.status) || (topic.value && topic.value !== group.topic)) continue;
      const item = el("li", "");
      const details = el("details", "", "page-result");
      const heading = el("summary", group.title + " · " + group.urls.length + " URL’s");
      heading.append(el("span", labels[group.status], "status " + group.status));
      const urls = el("ul", "", "issue-urls");
      for (const url of group.urls) urls.append(el("li", url, "muted"));
      details.append(heading, el("p", topicLabels[group.topic], "muted"), el("p", group.fix), urls);
      item.append(details);
      list.append(item);
    }
    if (!list.children.length) list.append(el("li", "Geen aandachtspunten binnen deze selectie.", "muted"));
  }

  severity.onchange = topic.onchange = renderFiltered;
  renderFiltered();
}

function renderTechnical(report, result) {
  const htmlPages = new Set(report.rows.filter((row) => row.status === "html").map((row) => row.final_url)).size;
  const missing = report.rows.filter((row) => row.status === "missing");
  const brokenLinks = missing.filter((row) => row.source);
  const summary = el("div", "", "summary");
  summary.append(el("strong", htmlPages + " HTML-pagina’s", "score"),
    el("span", dateLabel(report.checked_at), "muted"));
  result.append(summary, el("p", report.rows.length + " van maximaal " + report.limit +
    " URL’s gecontroleerd · " + brokenLinks.length + " kapotte interne links" +
    (report.limited ? " · crawl begrensd" : ""), "muted"));

  if (report.issue_summary) {
    const cards = el("div", "", "audit-cards");
    for (const [key, label] of [["error", "Fouten"], ["warning", "Waarschuwingen"], ["info", "Meldingen"]]) {
      const card = el("div", "", "audit-stat");
      card.append(el("span", label, "muted"), el("strong", report.issue_summary[key], "stat-" + key));
      cards.append(card);
    }
    result.append(cards);
  }
  if (report.comparison) {
    const comparison = report.comparison;
    result.append(el("p", "Vergelijking met " + dateLabel(comparison.previous_date) + " · " + comparison.shared +
      " gedeelde URL’s · " + comparison.added + " nieuw · " + comparison.removed + " niet opnieuw aangetroffen", "muted"));
  }
  renderIssues(report, result);
  addSection(result, "Sitemaps", report.sitemaps.map((item) => checkRow(item.url, item.status, item.detail)));
  if (!report.sitemaps.length) result.append(el("p", "Geen sitemapbestand gecontroleerd.", "muted"));
  addSection(result, "Dubbele metadata", report.duplicates.map((item) =>
    checkRow(item.label + " · " + item.value, "warning", item.urls.join(" · "))));

  const statuses = {html: "ok", missing: "error", other: "info", unknown: "warning", blocked: "info"};
  const pages = report.rows.map((row) => {
    const details = el("details", "", "page-result");
    const header = el("summary", row.url);
    const status = row.issues.length ? "warning" : statuses[row.status];
    header.append(el("span", row.http_status ? "HTTP " + row.http_status : labels[status], "status " + status));
    details.append(header);
    if (row.final_url && row.final_url !== row.url) details.append(el("p", "Eind-URL · " + row.final_url, "muted"));
    if (row.source) details.append(el("p", "Link vanaf " + row.source, "muted"));
    if (row.detail) details.append(el("p", row.detail, "muted"));
    if (row.incoming_count !== undefined) {
      const attributes = [row.incoming_count + " inkomende links binnen de crawl", row.depth === null ?
        "Geen klikroute gevonden" : row.depth + " klikken vanaf startpagina"];
      if (row.in_sitemap) attributes.push("In sitemap gevonden");
      if (row.status === "html") attributes.push(row.response_ms + " ms HTML", Math.round(row.html_bytes / 1024) + " KiB");
      details.append(el("p", attributes.join(" · "), "muted"));
    }
    const issues = el("ul", "");
    for (const issue of row.issues) issues.append(checkRow(issue.title, issue.status, issue.detail));
    if (row.issues.length) details.append(issues);
    else if (row.status === "html") details.append(el("p", "Geen aandachtspunten gevonden bij deze controles.", "muted"));
    const listItem = el("li", "");
    listItem.append(details);
    return listItem;
  });
  const pageSection = el("section", "", "audit-section");
  const pageSearch = el("input", "");
  pageSearch.type = "search";
  pageSearch.placeholder = "Zoek een URL";
  pageSearch.setAttribute("aria-label", "Zoek in gecontroleerde URL’s");
  const pageList = el("ul", "");
  pageList.append(...pages);
  pageSearch.oninput = () => {
    const value = pageSearch.value.trim().toLowerCase();
    for (const [index, page] of pages.entries()) page.hidden = !report.rows[index].url.toLowerCase().includes(value);
  };
  pageSection.append(el("h3", "Gecontroleerde URL’s"), pageSearch, pageList);
  result.append(pageSection);
}

function showError(error) {
  notify(error.message, true);
}

async function refreshHistory() {
  clearTimeout(historyTimer);
  const generation = ++historyGeneration;
  const id = selectedId;
  if (!id) {
    byId("history-panel").hidden = true;
    return;
  }
  const data = await api("history?site_id=" + id);
  if (generation !== historyGeneration) return;
  const previous = historySelect.dataset.site === String(id) ? historySelect.value : "";
  historySelect.dataset.site = String(id);
  historySelect.replaceChildren(el("option", "Meest recente audit"));
  historySelect.firstChild.value = "";
  for (const item of data.history) {
    const kind = item.kind === "site" ? "Site-audit" : "Pagina-audit";
    const score = item.score === null ? "" : " · " + item.score + " / 100";
    const option = el("option", kind + " · " + dateLabel(item.checked_at) + score);
    option.value = item.id;
    historySelect.append(option);
  }
  historySelect.value = data.history.some((item) => String(item.id) === previous) ? previous : "";
  byId("history-panel").hidden = !data.history.length;
  const auditId = historySelect.value || data.history[0]?.id;
  if (auditId) {
    const report = await api("history?site_id=" + id + "&audit_id=" + auditId);
    if (generation !== historyGeneration) return;
    selectedReport = report;
  }
  runningSiteId = data.running ? id : runningSiteId === id ? null : runningSiteId;
  render();
  if (data.running) {
    notify("Site-audit loopt. Je kunt ondertussen andere sites bekijken.");
    historyTimer = setTimeout(() => refreshHistory().catch(showError), 1800);
  } else if (data.failed) {
    notify("De site-audit kon niet worden opgeslagen. Probeer opnieuw.", true);
  } else if (data.history[0]?.kind === "site" && byId("notice").textContent.startsWith("Site-audit loopt")) {
    notify("Site-audit afgerond.");
  }
}

historySelect.onchange = () => refreshHistory().catch(showError);

function selectSite(id) {
  selectedId = id;
  selectedReport = null;
  clearTimeout(historyTimer);
  historyGeneration++;
  try {
    if (id) localStorage.setItem(sitePreference, String(id));
  } catch {}
  sitePicker.value = id ? String(id) : "";
  render();
  refreshSection();
}

sitePicker.onchange = () => selectSite(Number(sitePicker.value));

async function refresh(preferredId = selectedId ?? preferredSite) {
  ({sites} = await api("sites"));
  sitePicker.replaceChildren();
  const list = byId("site-list");
  list.replaceChildren();
  if (!sites.length) {
    const empty = el("option", "Geen sites");
    empty.value = "";
    sitePicker.append(empty);
    list.append(el("li", "Je hebt nog geen sites toegevoegd.", "muted"));
  }
  for (const site of sites) {
    const option = el("option", site.name);
    option.value = site.id;
    sitePicker.append(option);
    const item = el("li", "");
    item.append(el("strong", site.name), el("span", site.url, "muted"));
    list.append(item);
  }
  sitePicker.disabled = !sites.length;
  selectSite(sites.find((site) => site.id === preferredId)?.id ?? sites[0]?.id);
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
    if (selectedId === id) {
      historySelect.value = "";
      await refreshHistory();
    }
    notify(report.status === "complete" ? "SEO-check afgerond." : "SEO-check onvolledig. Bekijk de controle voor details.");
  } catch (error) {
    notify(error.message, true);
  } finally {
    auditRunning = false;
    render();
  }
};

siteAuditButton.onclick = async () => {
  const id = selectedId;
  auditRunning = true;
  render();
  try {
    await api("audits", {site_id: id, kind: "site", page_limit: Number(byId("crawl-limit").value)});
    runningSiteId = id;
    if (selectedId === id) {
      historySelect.value = "";
      await refreshHistory();
    }
  } catch (error) {
    showError(error);
  } finally {
    auditRunning = false;
    render();
  }
};

const sections = {
  overview: "SEO-overzicht",
  data: "Zoekwoorden & backlinks",
  "search-console": "Google Search Console",
  security: "Security Center",
  settings: "Instellingen",
};

function refreshSection() {
  if (!byId("audit-panel").hidden) refreshHistory().catch(showError);
  if (!byId("data-panel").hidden) refreshData();
  if (!byId("search-console-panel").hidden) refreshSearchConsole();
}

const menuToggle = byId("menu-toggle");
const sidebar = byId("app-sidebar");
function toggleMenu(open) {
  sidebar.classList.toggle("open", open);
  menuToggle.setAttribute("aria-expanded", String(open));
}
menuToggle.onclick = () => toggleMenu(!sidebar.classList.contains("open"));
sidebar.onkeydown = (event) => {
  if (event.key === "Escape" && sidebar.classList.contains("open")) {
    toggleMenu(false);
    menuToggle.focus();
  }
};

async function showSection(mode) {
  byId("overview").hidden = mode === "security" || mode === "settings";
  byId("settings").hidden = mode !== "settings";
  byId("security").hidden = mode !== "security";
  byId("audit-panel").hidden = mode !== "overview";
  byId("data-panel").hidden = mode !== "data";
  byId("search-console-panel").hidden = mode !== "search-console";
  for (const section of Object.keys(sections)) {
    const button = byId(section + "-nav");
    if (mode === section) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  toggleMenu(false);
  notify("");
  byId("page-title").textContent = sections[mode];
  byId("page-title").focus();
  refreshSection();
  if (mode === "settings") {
    refreshGoogleSettings();
    refreshBacklinkSettings();
  }
  if (mode !== "security") return;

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

for (const section of Object.keys(sections)) {
  byId(section + "-nav").onclick = () => showSection(section);
}
for (const link of document.querySelectorAll("[data-settings]")) link.onclick = () => showSection("settings");
refresh().catch(showError);
