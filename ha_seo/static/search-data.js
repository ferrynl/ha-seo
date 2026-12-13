"use strict";

let dataKind = "keywords";
let dataRequest = 0;
let backlinkPoll;
let keywordBusy = false;
let backlinkBusy = false;
const dataModes = {keywords: "live", backlinks: "live"};
const keywordFetch = byId("keyword-fetch");
const backlinkFetch = byId("backlinks-fetch");
const keywordProperty = byId("keyword-property");
const keywordPeriod = byId("keyword-period");

function dataFetchStatus(message, failed = false) {
  const status = byId("data-fetch-status");
  status.textContent = message;
  status.classList.toggle("error", failed);
}
const dataForm = byId("data-form");
const csvFormat = byId("backlink-csv-format");
const csvPicker = byId("csv-snapshot-source");
const selectedCsvSources = new Map();
const numberFormat = new Intl.NumberFormat("nl-NL", {maximumFractionDigits: 2});

function showDataRows(snapshot, parent, kind) {
  const keyword = kind === "keywords";
  const live = snapshot.live;
  const domains = kind === "domains";
  const googleLinks = snapshot.rows.some((row) => row.last_crawled !== undefined);
  const tableWrapper = el("div", "", "data-table");
  const table = el("table", "");
  const thead = el("thead", "");
  const headings = el("tr", "");
  const labels = domains ? ["Verwijzend domein", "Verwijzende hosts", "Autoriteit (0–100)", "PageRank-positie"] : keyword
    ? ["Zoekwoord", "Klikken", "Vertoningen", "CTR", "Positie", ...(live ? [] : ["Vorige positie"])]
    : ["Bron-URL", "Doel-URL", "Ankertekst", ...(live
      ? ["Rank", "Linktype", "Status", "Eerst gezien", "Laatst gezien", "Links op bronpagina"]
      : [...(googleLinks ? ["Laatst gecrawld"] : []), "In nieuwste export"])];
  for (const label of labels) {
    const cell = el("th", label);
    cell.scope = "col";
    headings.append(cell);
  }
  thead.append(headings);
  const tbody = el("tbody", "");
  table.append(thead, tbody);
  tableWrapper.append(table);
  const search = el("input", "");
  search.type = "search";
  search.placeholder = domains ? "Zoek een verwijzend domein" : keyword ? "Zoek een zoekwoord" : "Zoek bron, doel of ankertekst";
  search.setAttribute("aria-label", search.placeholder);
  const total = el("p", "", "muted");
  const previous = el("button", "Vorige");
  const next = el("button", "Volgende");
  const pagination = el("div", "", "report-filters");
  pagination.append(previous, next);
  let page = 0;

  function renderRows() {
    const query = search.value.trim().toLowerCase();
    const filtered = snapshot.rows.filter((row) => {
      const content = domains ? row.domain : keyword ? row.query : [row.source, row.target, row.anchor].join(" ");
      return content.toLowerCase().includes(query);
    });
    const first = page * 50;
    tbody.replaceChildren();
    for (const item of filtered.slice(first, first + 50)) {
      const row = el("tr", "");
      const ctr = item.impressions ? numberFormat.format(100 * item.clicks / item.impressions) + "%" : "—";
      const values = domains
        ? [item.domain, ...["hosts", "authority", "rank"].map((key) => gscValue(key, item[key]))]
        : keyword
        ? [item.query, numberFormat.format(item.clicks), numberFormat.format(item.impressions), ctr,
          item.position == null ? "-" : numberFormat.format(item.position),
          ...(live ? [] : [item.previous_position == null ? "-" : numberFormat.format(item.previous_position)])]
        : [item.source, item.target || "-", item.anchor || "-", ...(live ? [
          item.rank ?? "-", item.dofollow == null ? "-" : item.dofollow ? "Follow" : "Nofollow",
          item.lost ? "Verloren" : item.broken ? "Kapotte doel-URL" : item.lost === false ? "Actief" : "-",
          item.first_seen?.slice(0, 10) || "-", item.last_seen?.slice(0, 10) || "-", item.count ?? "-",
        ] : [...(googleLinks ? [item.last_crawled || "-"] : []), item.new === undefined ? "-" : item.new ? "Nieuw" : "Al aanwezig"])];
      for (const value of values) row.append(el("td", value));
      tbody.append(row);
    }
    total.textContent = filtered.length ? (first + 1) + "–" + Math.min(first + 50, filtered.length) +
      " van " + filtered.length + " rijen" : "Geen overeenkomende rijen.";
    previous.disabled = !page;
    next.disabled = first + 50 >= filtered.length;
  }

  search.oninput = () => { page = 0; renderRows(); };
  previous.onclick = () => { page--; renderRows(); };
  next.onclick = () => { page++; renderRows(); };
  parent.append(search, tableWrapper, total, pagination);
  renderRows();
}

function renderSnapshot(snapshot, result, kind) {
  const keyword = kind === "keywords";
  const subtitle = snapshot.source + " · einddatum " + snapshot.date +
    (snapshot.previous_date ? " · vergeleken met " + snapshot.previous_date : "");
  result.append(el("p", subtitle, "muted"));
  const cards = el("div", "", "audit-cards");
  const metricNames = keyword ? [["clicks", "Klikken"], ["impressions", "Vertoningen"]] :
    [["backlinks", snapshot.rows.some((row) => row.last_crawled !== undefined) ? "Bronpagina’s" : "Backlinks"], ["hosts", "Verwijzende hosts"], ["new", "Nieuw in export"], ["absent", "Ontbreekt in export"]];
  for (const [key, name] of metricNames) {
    const card = el("div", "", "audit-stat");
    const value = snapshot.metrics[key];
    card.append(el("span", name, "muted"), el("strong", value == null ? "—" : numberFormat.format(value)));
    cards.append(card);
  }
  result.append(cards);
  if (!keyword) {
    for (const [key, title] of [["referring_hosts", "Meest voorkomende verwijzende hosts"], ["anchors", "Meest voorkomende ankerteksten"]]) {
      const items = snapshot.metrics[key].map(([value, count]) => el("li", value + " · " + count));
      addSection(result, title, items);
    }
  }
  showDataRows(snapshot, result, kind);
}

function renderLiveData(report, result, kind) {
  if (!report) {
    result.append(el("p", "Voor deze site zijn nog geen API-gegevens opgehaald.", "muted"));
    return;
  }
  if (report.source === "CrawlGraph") {
    result.append(el("p", "CrawlGraph / Common Crawl · " + report.target + " · " + report.release +
      " · " + dateLabel(report.date), "muted"));
    result.append(el("p", numberFormat.format(report.rows.length) + " van " + numberFormat.format(report.total) +
      " verwijzende domeinen in de index" + (report.limited ? " · gekozen maximum bereikt" : "") + ".", "muted"));
    showDataRows({rows: report.rows, live: true}, result, "domains");
    return;
  }
  const keyword = kind === "keywords";
  const subtitle = keyword ? report.property + " · " + report.start + " t/m " + report.end
    : report.source + " · " + report.target + " · " + dateLabel(report.date);
  result.append(el("p", subtitle, "muted"));
  const cards = el("div", "", "audit-cards");
  const values = keyword ? report.totals : report.metrics;
  const labels = keyword ? gscMetrics : [["backlinks", "Backlinks volgens provider"],
    ["referring_domains", "Verwijzende domeinen"], ["broken_backlinks", "Kapotte backlinks"], ["rank", "Rank (0–100)"]];
  for (const [key, name] of labels) {
    const card = el("div", "", "audit-stat");
    card.append(el("span", name, "muted"), el("strong", gscValue(key, values?.[key])));
    cards.append(card);
  }
  result.append(cards);
  const rows = keyword ? report.queries.map((row) => ({...row, query: row.label})) : report.rows;
  if (keyword && report.queries_limited) {
    result.append(el("p", "De limiet van " + numberFormat.format(report.keyword_limit) + " zoekwoorden is bereikt.", "muted"));
  } else if (keyword) {
    result.append(el("p", "Google kan zoekopdrachten anonimiseren en beperkt welke rijen het deelt.", "muted"));
  } else {
    const state = {live: "Actief", lost: "Verloren", all: "Actief en verloren"}[report.status];
    const count = report.total == null ? "" : " · resultaatset provider: " + numberFormat.format(report.total) + " rijen";
    result.append(el("p", state + " · " + numberFormat.format(rows.length) + " unieke links opgehaald" +
      count + (report.limited ? " · gekozen maximum bereikt" : ""), "muted"));
    for (const [field, title] of [["host", "Verwijzende hosts in opgehaalde rijen"], ["anchor", "Ankerteksten in opgehaalde rijen"]]) {
      const counts = new Map();
      for (const row of rows) {
        const value = row[field];
        if (value) counts.set(value, (counts.get(value) || 0) + 1);
      }
      addSection(result, title, [...counts].sort((a, b) => b[1] - a[1]).slice(0, 10)
        .map(([value, n]) => el("li", value + " · " + numberFormat.format(n))));
    }
  }
  showDataRows({rows, live: true}, result, kind);
}

function refreshCsvForm(kind) {
  const keyword = kind === "keywords";
  const google = !keyword && csvFormat.value !== "generic";
  csvFormat.hidden = csvFormat.disabled = keyword;
  csvFormat.labels[0].hidden = keyword;
  const source = byId("data-source");
  source.hidden = source.disabled = google;
  source.labels[0].hidden = google;
  byId("data-hint").textContent = keyword ? "Gebruik de zoekopdrachten-CSV uit Google Search Console." :
    google ? "Upload de gekozen export onder Links → Externe links exporteren. Maximaal 100.000 rijen en 24 MiB." :
      "Kolommen: Source URL, Target URL en optioneel Anchor Text.";
}

csvFormat.onchange = () => refreshCsvForm(dataKind);
csvPicker.onchange = () => {
  selectedCsvSources.set(selectedId + ":" + dataKind, csvPicker.value);
  refreshData();
};

async function refreshData() {
  clearTimeout(backlinkPoll);
  const request = ++dataRequest;
  const siteId = selectedId;
  const kind = dataKind;
  const mode = dataModes[kind];
  const result = byId("data-result");
  const connection = byId("data-connection");
  byId("keywords-nav").setAttribute("aria-pressed", String(kind === "keywords"));
  byId("backlinks-nav").setAttribute("aria-pressed", String(kind === "backlinks"));
  byId("data-live").setAttribute("aria-pressed", String(mode === "live"));
  byId("data-csv").setAttribute("aria-pressed", String(mode === "csv"));
  refreshCsvForm(kind);
  byId("csv-source-picker").hidden = true;
  byId("data-source").placeholder = kind === "keywords" ? "Google Search Console · Nederland" : "Naam van backlinkprovider";
  dataForm.querySelector('button[type="submit"]').disabled = !siteId;
  keywordFetch.hidden = backlinkFetch.hidden = connection.hidden = true;
  keywordProperty.replaceChildren();
  dataFetchStatus("");
  result.textContent = siteId ? "Gegevens laden." : "Selecteer eerst een site.";
  if (!siteId) return;

  try {
    if (mode === "csv") {
      const source = selectedCsvSources.get(siteId + ":" + kind);
      const path = "data?kind=" + kind + "&site_id=" + siteId;
      let {snapshot, sources} = await api(path + (source ? "&source=" + encodeURIComponent(source) : ""));
      if (!snapshot && source && sources.length) ({snapshot, sources} = await api(path));
      if (request !== dataRequest) return;
      result.replaceChildren();
      csvPicker.replaceChildren(...sources.map((item) => new Option(item, item)));
      byId("csv-source-picker").hidden = sources.length < 2;
      if (snapshot) {
        csvPicker.value = snapshot.source;
        renderSnapshot(snapshot, result, kind);
      }
      else result.append(el("p", "Importeer een CSV voor dit rapport.", "muted"));
      return;
    }
    const keyword = kind === "keywords";
    const path = (keyword ? "search-console" : "backlinks") + "?site_id=" + siteId;
    const data = await api(path);
    if (request !== dataRequest) return;
    const ready = keyword ? data.connected : data.configured;
    connection.hidden = ready;
    keywordFetch.hidden = !keyword || !ready;
    backlinkFetch.hidden = keyword || !ready;
    if (keyword && data.report) {
      keywordProperty.append(new Option(data.report.property, data.report.property));
      keywordPeriod.value = String(data.report.days);
    }
    if (!keyword) {
      backlinkFetch.querySelector('button[type="submit"]').disabled = data.running;
      if (data.running) watchBacklinks(path, request);
      else if (data.last_error) dataFetchStatus(data.last_error, true);
    }
    result.replaceChildren();
    if (data.report || !data.running) renderLiveData(data.report, result, kind);
  } catch (error) {
    if (request === dataRequest) result.textContent = error.message;
  }
}

function watchBacklinks(path, request) {
  dataFetchStatus("Backlinks worden opgehaald.");
  backlinkPoll = setTimeout(async () => {
    if (request !== dataRequest || byId("data-panel").hidden) return;
    try {
      const {running} = await api(path + "&status_only=1");
      if (request !== dataRequest) return;
      if (running) watchBacklinks(path, request);
      else await refreshData();
    } catch (error) {
      if (request === dataRequest) {
        backlinkFetch.querySelector('button[type="submit"]').disabled = false;
        dataFetchStatus(error.message, true);
      }
    }
  }, 1800);
}

async function runKeywordAction(action, input, onSuccess) {
  if (keywordBusy) return;
  const request = dataRequest;
  keywordBusy = true;
  for (const button of keywordFetch.querySelectorAll("button")) button.disabled = true;
  dataFetchStatus(action === "properties" ? "Google-properties laden." : "Zoekwoorden ophalen.");
  try {
    const data = await api("search-console", {action, site_id: selectedId, ...input});
    if (request === dataRequest) await onSuccess(data);
  } catch (error) {
    if (request === dataRequest) dataFetchStatus(error.message, true);
  } finally {
    keywordBusy = false;
    for (const button of keywordFetch.querySelectorAll("button")) button.disabled = false;
  }
}

byId("keyword-properties").onclick = () => runKeywordAction("properties", {}, ({properties}) => {
  const chosen = keywordProperty.value;
  keywordProperty.replaceChildren(...properties.map((item) => new Option(item, item)));
  if (properties.includes(chosen)) keywordProperty.value = chosen;
  dataFetchStatus(properties.length ? "" : "Google heeft geen property teruggegeven die bij deze website past.");
});

keywordFetch.onsubmit = (event) => {
  event.preventDefault();
  runKeywordAction("sync", {property: keywordProperty.value, days: Number(keywordPeriod.value)}, refreshData);
};

backlinkFetch.onsubmit = async (event) => {
  event.preventDefault();
  if (backlinkBusy) return;
  const request = dataRequest;
  const button = backlinkFetch.querySelector('button[type="submit"]');
  backlinkBusy = button.disabled = true;
  try {
    await api("backlinks", {action: "sync", site_id: selectedId, limit: Number(byId("backlink-limit").value)});
    backlinkBusy = false;
    if (request === dataRequest) await refreshData();
  } catch (error) {
    if (request === dataRequest) dataFetchStatus(error.message, true);
  } finally {
    backlinkBusy = false;
    if (request === dataRequest) button.disabled = false;
  }
};

byId("data-live").onclick = () => { dataModes[dataKind] = "live"; refreshData(); };
byId("data-csv").onclick = () => { dataModes[dataKind] = "csv"; refreshData(); };
byId("keywords-nav").onclick = () => { dataKind = "keywords"; refreshData(); };
byId("backlinks-nav").onclick = () => { dataKind = "backlinks"; refreshData(); };
dataForm.onsubmit = async (event) => {
  event.preventDefault();
  const file = byId("data-file").files[0];
  const submit = dataForm.querySelector('button[type="submit"]');
  const google = dataKind === "backlinks" && csvFormat.value !== "generic";
  const maximum = google ? 24 * 1024 * 1024 : 512 * 1024;
  if (!file || file.size > maximum) {
    notify("Kies een CSV-bestand van maximaal " + (google ? "24 MiB." : "512 KiB."), true);
    return;
  }
  const input = Object.fromEntries(new FormData(dataForm));
  const siteId = selectedId;
  const kind = dataKind;
  submit.disabled = true;
  try {
    const result = await api("data", {...input, site_id: siteId, kind, csv: await file.text()});
    byId("data-file").value = "";
    dataModes[kind] = "csv";
    selectedCsvSources.set(siteId + ":" + kind, result.source);
    notify(result.rows + " gegevensrijen opgeslagen.");
    await refreshData();
  } catch (error) {
    showError(error);
  } finally {
    submit.disabled = !selectedId;
  }
};
