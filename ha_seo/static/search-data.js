"use strict";

let dataKind = "keywords";
let dataRequest = 0;
const dataForm = byId("data-form");
const numberFormat = new Intl.NumberFormat("nl-NL", {maximumFractionDigits: 2});

function showDataRows(snapshot, parent, kind) {
  const keyword = kind === "keywords";
  const tableWrapper = el("div", "", "data-table");
  const table = el("table", "");
  const thead = el("thead", "");
  const headings = el("tr", "");
  const labels = keyword ? ["Zoekwoord", "Klikken", "Vertoningen", "CTR", "Positie", "Vorige positie"] :
    ["Bron-URL", "Doel-URL", "Ankertekst", "In nieuwste export"];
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
  search.placeholder = keyword ? "Zoek een zoekwoord" : "Zoek bron, doel of ankertekst";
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
      const content = keyword ? row.query : [row.source, row.target, row.anchor].join(" ");
      return content.toLowerCase().includes(query);
    });
    const first = page * 50;
    tbody.replaceChildren();
    for (const item of filtered.slice(first, first + 50)) {
      const row = el("tr", "");
      const ctr = item.impressions ? numberFormat.format(100 * item.clicks / item.impressions) + "%" : "—";
      const values = keyword ? [item.query, numberFormat.format(item.clicks), numberFormat.format(item.impressions), ctr,
        item.position == null ? "—" : numberFormat.format(item.position),
        item.previous_position == null ? "—" : numberFormat.format(item.previous_position)] :
        [item.source, item.target, item.anchor || "—", item.new === undefined ? "—" : item.new ? "Nieuw" : "Al aanwezig"];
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
    [["backlinks", "Backlinks"], ["hosts", "Verwijzende hosts"], ["new", "Nieuw in export"], ["absent", "Ontbreekt in export"]];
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

async function refreshData() {
  const request = ++dataRequest;
  const siteId = selectedId;
  const kind = dataKind;
  const result = byId("data-result");
  byId("keywords-nav").setAttribute("aria-pressed", String(kind === "keywords"));
  byId("backlinks-nav").setAttribute("aria-pressed", String(kind === "backlinks"));
  byId("data-hint").textContent = kind === "keywords" ?
    "Gebruik de zoekopdrachten-CSV uit Google Search Console met klikken, vertoningen en positie." :
    "Kolommen: Source URL, Target URL en optioneel Anchor Text.";
  byId("data-source").placeholder = kind === "keywords" ? "Google Search Console · Nederland" : "Naam van backlinkprovider";
  dataForm.querySelector('button[type="submit"]').disabled = !siteId;
  result.textContent = siteId ? "Gegevens laden…" : "Selecteer eerst een site.";
  if (!siteId) return;
  try {
    const {snapshot} = await api("data?kind=" + kind + "&site_id=" + siteId);
    if (request !== dataRequest) return;
    result.replaceChildren();
    if (snapshot) renderSnapshot(snapshot, result, kind);
    else result.append(el("p", "Importeer een CSV voor dit rapport.", "muted"));
  } catch (error) {
    if (request === dataRequest) result.textContent = error.message;
  }
}

byId("keywords-nav").onclick = () => { dataKind = "keywords"; refreshData(); };
byId("backlinks-nav").onclick = () => { dataKind = "backlinks"; refreshData(); };
dataForm.onsubmit = async (event) => {
  event.preventDefault();
  const file = byId("data-file").files[0];
  const submit = dataForm.querySelector('button[type="submit"]');
  if (!file || file.size > 512 * 1024) {
    notify("Kies een CSV-bestand van maximaal 512 KiB.", true);
    return;
  }
  const input = Object.fromEntries(new FormData(dataForm));
  const siteId = selectedId;
  const kind = dataKind;
  submit.disabled = true;
  try {
    const result = await api("data", {...input, site_id: siteId, kind, csv: await file.text()});
    byId("data-file").value = "";
    notify(result.rows + " gegevensrijen opgeslagen.");
    await refreshData();
  } catch (error) {
    showError(error);
  } finally {
    submit.disabled = !selectedId;
  }
};
