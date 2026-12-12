const {test, expect} = require("@playwright/test");

test("site aanmaken en terugvinden na herladen", async ({page}, testInfo) => {
  await page.goto("/");
  const name = "Testwinkel " + testInfo.project.name;
  await page.getByLabel("Naam", {exact: true}).fill(name);
  await page.getByLabel("Pagina-URL of domein").fill("https://" + testInfo.project.name + ".example.org/");
  await page.getByRole("button", {name: "Site opslaan"}).click();
  await expect(page.getByRole("status")).toHaveText("Site opgeslagen.");
  await page.reload();
  await expect(page.getByRole("button", {name: new RegExp(name)})).toBeVisible();
});

test("site-audit uitvoeren, filteren en terugvinden in geschiedenis", async ({page}) => {
  await page.goto("/");
  await page.getByRole("button", {name: /Voorbeeldwinkel/}).click();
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
  await page.getByRole("button", {name: /Voorbeeldwinkel/}).click();
  await page.getByRole("button", {name: "Zoekwoorden & backlinks"}).click();

  async function importCSV(name, csv) {
    await page.getByLabel("Bron", {exact: true}).fill(name);
    await page.getByLabel("Einddatum van de export").fill("2026-12-12");
    await page.getByLabel("CSV-bestand").setInputFiles({
      name: "rapport.csv", mimeType: "text/csv", buffer: Buffer.from(csv),
    });
    await page.getByRole("button", {name: "Importeer gegevens"}).click();
    await expect(page.getByRole("status")).toHaveText("1 gegevensrijen opgeslagen.");
  }

  await page.getByText("CSV importeren", {exact: true}).click();
  const term = "wc papier " + testInfo.project.name;
  await importCSV("Search Console", "Top queries,Clicks,Impressions,Position\n" + term + ",11,200,7.2\n");
  await expect(page.getByRole("cell", {name: term, exact: true})).toBeVisible();
  await page.getByRole("button", {name: "Backlinks", exact: true}).click();
  await importCSV("Voorbeeldbron", "Source URL,Target URL,Anchor Text\nhttps://news.example.org/artikel,https://example.com/,Vergelijk\n");
  await expect(page.getByRole("cell", {name: "Vergelijk", exact: true})).toBeVisible();

  await page.getByRole("button", {name: "Security Center", exact: true}).click();
  await expect(page.getByRole("link", {name: "Download diagnoserapport"})).toBeVisible();
  const result = await page.request.get("/api/security");
  expect(result.ok()).toBe(true);
  expect((await result.json()).app).toBe("HA SEO");
});
