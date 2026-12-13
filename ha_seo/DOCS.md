# HA SEO

Open **Instellingen → Mijn sites** en voeg per site een naam en een openbaar domein of een volledige pagina-URL toe. Een domein zonder schema wordt als HTTPS opgeslagen. Selecteer de site bovenaan, open **Audits** en kies **Pagina-audit** of **Site-audit**. De score is het percentage geslaagde controles op de gekozen pagina. Een onbereikbare pagina krijgt geen score.

De eerste audit controleert HTTP-status, redirects, HTTPS, titel, meta description, H1, canonical, noindex-instructies, taal en alt-attributen. De audit telt unieke links per hostnaam, vraagt robots.txt op en telt de gedeclareerde sitemap-URL’s. De controle gebruikt opgehaalde HTML en voert geen JavaScript uit.

## Technische site-audit

Kies 12, 25 of 50 URL’s. De site-audit volgt interne links en sitemaps binnen een tijdslimiet. De app respecteert robots.txt voor HA SEO en houdt de crawl op het opgegeven domein, inclusief een eventuele www-variant. URL’s met zoekparameters worden alleen meegenomen als startpagina. De app leest maximaal vijf sitemapbestanden. Als robots.txt geen bruikbare sitemapverwijzing geeft, probeert de app `/sitemap.xml`.

Bekijk per URL de HTTP-status, redirects en SEO-aandachtspunten. Kapotte interne links zijn gecontroleerde linkdoelen die met HTTP 404 of 410 antwoordden. Dubbele titels en meta descriptions worden alleen binnen de gecontroleerde HTML-pagina’s vergeleken.

Open in **Auditgeschiedenis** eerder bewaarde rapporten. Er blijven maximaal 20 pagina-audits en 20 site-audits per site bewaard. De laatste pagina-audit uit 0.1.0 wordt automatisch overgenomen.

## Rapporten

Filter aandachtspunten op ernst en thema en open een groep om de getroffen URL’s en een hersteladvies te bekijken. De paginaweergave toont onder meer klikdiepte, inkomende interne links binnen de crawl, indexeringsaanwijzingen, canonical, viewport, hreflang, JSON-LD en gemeten HTML-tijd en -grootte. De HTML-metingen omvatten de aanvraag en download. Er wordt geen browser gerenderd voor Core Web Vitals. Een volgende site-audit met dezelfde limiet vergelijkt bevindingen op gedeelde, gemeten URL’s.

## Zoekwoorden en backlinks

Open **Zoekwoorden & backlinks**, kies een site en importeer een CSV-bestand van maximaal 512 KiB en 2.000 regels.

- **Zoekwoorden** accepteert een Zoekopdrachten-export uit Google Search Console met Query, Clicks, Impressions en Position of de Nederlandse kolomnamen. CTR wordt berekend per rij. Positie is de gemiddelde positie uit de export.
- **Backlinks** accepteert Source URL en Target URL, optioneel Anchor Text. Doel-URL’s horen bij de gekozen site. Links worden lokaal geteld per bron- en doel-URL. De tab toont verwijzende hosts, ankerteksten en welke links erbij komen of ontbreken in de volgende export.
- Vul een einddatum en een consistente bronnaam in. Gebruik voor vergelijkingen dezelfde filters en perioden. Ontbreken in een volgende export bewijst niet dat een backlink verdwenen is. De app vergelijkt met de vorige export van dezelfde bron en bewaart de tien recentste exports per site en rapport.

### Gegevens via de API

Onder **Zoekwoorden & backlinks → API-gegevens** laad je Google-properties voor de actieve website en kies je een periode. HA SEO haalt de zoekopdrachten in batches op, tot maximaal 25.000 rijen per opgeslagen rapport. Google levert niet alle individuele zoekopdrachten, bijvoorbeeld vanwege anonimisering. De kaarten tonen de afzonderlijk opgehaalde propertytotalen.

Vraag een [gratis CrawlGraph API-sleutel](https://crawlgraph.com/docs/api) aan en vul die in onder **Instellingen → CrawlGraph voor verwijzende domeinen**. Kies onder **Backlinks → API-gegevens** hoeveel domeinen je wilt ophalen. Elke handmatige opvraging gebruikt één van de 15 gratis maandelijkse aanvragen. De tabel toont domeinen, hosts, autoriteit, PageRank-positie en de gebruikte Common Crawl-release. Eerdere DataForSEO-rapporten zijn zichtbaar totdat je ze vervangt door een nieuw rapport.

Kies voor Google-exports onder **Backlinks → CSV importeren** het formaat **Nieuwste links** of **Meer voorbeeldlinks**. Download het bijbehorende CSV-bestand in Search Console onder **Links → Externe links exporteren**. Per Google-export ondersteunt de app maximaal 100.000 rijen en 24 MiB. Bij een export zonder doel-URL toont HA SEO alleen de bekende bronpagina en eventuele crawldatum. De twee Google-exports kun je onder **CSV-gegevens** afzonderlijk bekijken.

HA SEO bewaart de API-inloggegevens in de lokale appdatabase. Behandel appback-ups als vertrouwelijk. Onder **CSV-gegevens** kun je eerder geïmporteerde rapporten blijven bekijken.

## Google Search Console

1. Schakel in je Google Cloud-project de [Search Console API](https://console.cloud.google.com/apis/library/searchconsole.googleapis.com) in.
2. Open **Instellingen → Google Search Console** in HA SEO. Maak in Google Auth Platform een OAuth-client van het type **Webapplicatie** en voeg de oorsprong uit HA SEO toe onder **Geautoriseerde JavaScript-oorsprongen**. Open Home Assistant via het bijbehorende HTTPS-domein.
3. Voeg je Google-account toe als testgebruiker als je OAuth-app op **Testen** staat. Bij externe apps verloopt die testtoegang doorgaans na zeven dagen.
4. Vul het client-ID en clientgeheim in HA SEO in. Klik op **Koppeling voorbereiden** en daarna op **Inloggen bij Google**. Geef leestoegang met het Google-account dat de property kan bekijken. Eerdere geldige koppelingen blijven bij een upgrade werken.
5. Ga naar **Google Search Console** in het menu, kies een website in de bovenbalk, laad de bijpassende properties en haal gegevens voor de laatste 7, 28 of 90 rapportdagen op. Zowel domeinproperties als URL-prefixproperties worden ondersteund.

Het rapport bevat Google-webzoekresultaten met klikken, vertoningen, CTR en gemiddelde positie. Kies in de grafiek een meting om het verloop per dag te bekijken. De totalen komen rechtstreeks uit een afzonderlijke Google-aanvraag. Het Search Console-overzicht toont maximaal 500 rijen per tabel. De uitgebreide zoekwoordentabel staat onder **Zoekwoorden & backlinks**. Google kan geanonimiseerde zoekopdrachten weglaten en de laatste dagen ontbreken zolang Google de data verwerkt.

HA SEO bewaart het laatst geslaagde rapport per site en de OAuth-gegevens in de lokale appdatabase. Behandel appback-ups als vertrouwelijk. Ontkoppelen verwijdert de gegevens van de Google-module uit HA SEO. Wil je ook het token bij de bron intrekken, verwijder dan de toegang via [je Google-account](https://myaccount.google.com/connections).

## Security Center

De app gebruikt de gedeelde Python-core van [Security Center](https://github.com/ferrynl/Security-Center/tree/9f8a30a584a871fce07c5b11c843a3583c7600aa) onder MIT-licentie. Die versie is vastgelegd in de app, zodat er tijdens het starten geen code wordt gedownload. Het diagnosepaneel controleert de Ingress-configuratie, toegang buiten Ingress, wijzigingsverzoeken en databasebestandsrechten. Het JSON-exportbestand bevat alleen de beveiligingsdiagnose. Er is in deze versie geen bron aangesloten voor CVE-scanresultaten.

Home Assistant Ingress is beperkt tot beheerders. Er wordt geen hostpoort gepubliceerd. Uitgaande audits gebruiken HTTP en HTTPS op standaardpoorten. De app controleert openbare DNS-adressen bij elke redirect en maakt rechtstreeks verbinding met een goedgekeurd adres. Sitegegevens en de auditgeschiedenis worden in de Home Assistant-appmap opgeslagen en vallen onder de appback-up.
