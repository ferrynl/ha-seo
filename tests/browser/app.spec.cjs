const {test, expect} = require("@playwright/test");

async function openSection(page, name) {
  const menu = page.getByRole("button", {name: "Menu", exact: true});
  if (await menu.isVisible()) await menu.click();
  await page.getByRole("navigation", {name: "Onderdelen"}).getByRole("button", {name, exact: true}).click();
}

test("site aanmaken en terugvinden na herladen", async ({page}, testInfo) => {
  await page.goto("/");
  await expect(page.getByText("Versie 0.5.1", {exact: true})).toBeVisible();
  await openSection(page, "Instellingen");
  const name = "Testwinkel " + testInfo.project.name;
  await page.getByLabel("Naam", {exact: true}).fill(name);
  await page.getByLabel("Pagina-URL of domein").fill("https://" + testInfo.project.name + ".example.org/");
  await page.getByRole("button", {name: "Site opslaan"}).click();
  await expect(page.locator("#notice")).toHaveText("Site opgeslagen.");
  await page.reload();
  const picker = page.getByLabel("Website", {exact: true});
  await expect(picker.locator("option:checked")).toHaveText(name);
  await expect(page.locator("#audit-url")).toHaveText("https://" + testInfo.project.name + ".example.org/");
  await picker.selectOption({label: "Voorbeeldwinkel"});
  await expect(page.locator("#audit-url")).toHaveText("https://example.com/");
});

test("site-audit uitvoeren, filteren en terugvinden in geschiedenis", async ({page}) => {
  await page.goto("/");
  await page.getByLabel("Website", {exact: true}).selectOption({label: "Voorbeeldwinkel"});
  await page.getByLabel("Crawllimiet").selectOption("12");
  const historyResponse = await page.request.get("/api/history?site_id=1");
  const previous = (await historyResponse.json()).history[0]?.id || 0;
  await page.getByRole("button", {name: "Site-audit", exact: true}).click();
  await expect.poll(async () => {
    const result = await page.request.get("/api/history?site_id=1");
    return (await result.json()).history[0]?.id || 0;
  }).toBeGreaterThan(previous);
  await expect(page.getByRole("heading", {name: "Alle aandachtspunten"})).toBeVisible();
  await page.getByLabel("Ernst", {exact: true}).selectOption("error");
  await page.locator("summary").filter({hasText: "Kapotte URL · 1 URL’s"}).click();
  await expect(page.getByText("Herstel de pagina of pas de verwijzende links en sitemap aan.")).toBeVisible();
  await page.getByRole("searchbox", {name: "Zoek in gecontroleerde URL’s"}).fill("/verdwenen");
  const checkedPages = page.locator("section").filter({has: page.getByRole("heading", {name: "Gecontroleerde URL’s"})}).last();
  await expect(checkedPages.locator(":scope > ul > li:visible")).toHaveCount(1);
  await page.reload();
  await expect(page.getByLabel("Auditgeschiedenis")).toBeVisible();
  await expect(page.getByRole("heading", {name: "Alle aandachtspunten"})).toBeVisible();
});

test("zoekwoorden en backlinks importeren en Security Center openen", async ({page}, testInfo) => {
  await page.goto("/");
  await page.getByLabel("Website", {exact: true}).selectOption({label: "Voorbeeldwinkel"});
  await openSection(page, "Zoekwoorden & backlinks");

  async function importCSV(name, csv) {
    await page.getByLabel("Bron", {exact: true}).fill(name);
    await page.getByLabel("Einddatum van de export").fill("2026-12-12");
    await page.getByLabel("CSV-bestand").setInputFiles({
      name: "rapport.csv", mimeType: "text/csv", buffer: Buffer.from(csv),
    });
    await page.getByRole("button", {name: "Importeer gegevens"}).click();
    await expect(page.locator("#notice")).toHaveText("1 gegevensrijen opgeslagen.");
  }

  await page.getByText("CSV importeren", {exact: true}).click();
  const term = "wc papier " + testInfo.project.name;
  await importCSV("Search Console", "Top queries,Clicks,Impressions,Position\n" + term + ",11,200,7.2\n");
  await expect(page.getByRole("cell", {name: term, exact: true})).toBeVisible();
  await page.getByRole("button", {name: "Backlinks", exact: true}).click();
  await importCSV("Voorbeeldbron", "Source URL,Target URL,Anchor Text\nhttps://news.example.org/artikel,https://example.com/,Vergelijk\n");
  await expect(page.getByRole("cell", {name: "Vergelijk", exact: true})).toBeVisible();

  await openSection(page, "Security Center");
  await expect(page.getByRole("link", {name: "Download diagnoserapport"})).toBeVisible();
  const result = await page.request.get("/api/security");
  expect(result.ok()).toBe(true);
  expect((await result.json()).app).toBe("HA SEO");
});

test("Search Console koppelen, ophalen en terugvinden na herladen", async ({page}) => {
  await page.route("https://accounts.google.com/gsi/client", (route) => route.fulfill({
    contentType: "application/javascript",
    body: "globalThis.google = {accounts: {oauth2: {initCodeClient: ({callback}) => ({requestCode: () => callback({code: 'fixture-code'})})}}};",
  }));
  await page.goto("/");
  await openSection(page, "Instellingen");
  await page.getByLabel("Client-ID").fill("fixture.apps.googleusercontent.com");
  await page.getByLabel("Clientgeheim").fill("test-secret");
  await page.getByRole("button", {name: "Koppeling voorbereiden"}).click();
  await page.getByRole("button", {name: "Inloggen bij Google"}).click();
  await expect(page.getByText("Google-account gekoppeld met leestoegang.")).toBeVisible();
  await openSection(page, "Zoekwoorden & backlinks");
  await page.getByRole("button", {name: "Google-properties laden"}).click();
  await expect(page.locator("#keyword-fetch").getByLabel("Google-property", {exact: true})).toHaveValue("sc-domain:example.com");
  await page.getByRole("button", {name: "Zoekwoorden ophalen"}).click();
  await expect(page.getByRole("cell", {name: "wc papier", exact: true})).toBeVisible();
  await openSection(page, "Google Search Console");
  await page.getByRole("button", {name: "Properties laden"}).click();
  await expect(page.locator("#gsc-sync").getByLabel("Google-property")).toHaveValue("sc-domain:example.com");
  await page.locator("#gsc-sync").getByLabel("Periode", {exact: true}).selectOption("7");
  await page.getByRole("button", {name: "Gegevens ophalen"}).click();
  await expect(page.getByRole("cell", {name: "wc papier", exact: true})).toBeVisible();
  await expect(page.getByRole("img", {name: /Klikken per dag/})).toBeVisible();
  await page.getByRole("button", {name: "Pagina's", exact: true}).click();
  await expect(page.getByRole("cell", {name: "https://example.com/", exact: true})).toBeVisible();

  await page.reload();
  await openSection(page, "Google Search Console");
  await expect(page.getByRole("cell", {name: "wc papier", exact: true})).toBeVisible();
  await openSection(page, "Instellingen");
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", {name: "Google-account ontkoppelen"}).click();
  await expect(page.getByLabel("Client-ID")).toBeVisible();
});

test("verwijzende domeinen via CrawlGraph ophalen en na herladen bekijken", async ({page}) => {
  await page.goto("/");
  await openSection(page, "Instellingen");
  await page.getByLabel("CrawlGraph API-sleutel").fill("cg_live_fixture_test_key");
  await page.getByRole("button", {name: "API-gegevens opslaan"}).click();
  await expect(page.getByText("API-gegevens opgeslagen.", {exact: true})).toBeVisible();
  await openSection(page, "Zoekwoorden & backlinks");
  await page.getByRole("button", {name: "Backlinks", exact: true}).click();
  await page.getByRole("button", {name: "Verwijzende domeinen ophalen"}).click();
  await expect(page.getByRole("cell", {name: "news.example.org", exact: true})).toBeVisible();
  await page.reload();
  await openSection(page, "Zoekwoorden & backlinks");
  await page.getByRole("button", {name: "Backlinks", exact: true}).click();
  await expect(page.getByRole("cell", {name: "news.example.org", exact: true})).toBeVisible();
  await openSection(page, "Instellingen");
  await page.getByRole("button", {name: "API-gegevens verwijderen"}).click();
  await expect(page.getByRole("button", {name: "API-gegevens verwijderen"})).toBeHidden();
});

test("Google Links-export importeren zonder doel-URL", async ({page}) => {
  await page.goto("/");
  await openSection(page, "Zoekwoorden & backlinks");
  await page.getByRole("button", {name: "Backlinks", exact: true}).click();
  await page.getByText("CSV importeren", {exact: true}).click();
  await page.getByLabel("CSV-formaat").selectOption("google_latest");
  await page.getByLabel("Einddatum van de export").fill("2026-12-13");
  await page.getByLabel("CSV-bestand").setInputFiles({
    name: "Latest links.csv", mimeType: "text/csv",
    buffer: Buffer.from("Links,Last crawled\nhttps://review.example.org/papier,2026-12-09\n"),
  });
  await page.getByRole("button", {name: "Importeer gegevens"}).click();
  await expect(page.getByRole("cell", {name: "https://review.example.org/papier", exact: true})).toBeVisible();
  await expect(page.getByRole("cell", {name: "2026-12-09", exact: true})).toBeVisible();
});
