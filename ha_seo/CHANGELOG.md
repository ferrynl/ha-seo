# Wijzigingen

## 0.5.1

- Verwijzende domeinen ophalen via CrawlGraph en Common Crawl met een gratis API-sleutel.
- Google Search Console-links rechtstreeks importeren als nieuwste links of voorbeeldlinks, tot 100.000 rijen en 24 MiB per export.
- CSV-bronnen afzonderlijk bekijken. Bij bronpagina-exports blijft de doel-URL leeg wanneer Google die niet meegeeft.

## 0.5.0

- Zoekwoorden via de API ophalen in het bestaande zoekwoordenrapport, met maximaal 25.000 rijen per periode en officiële Search Console-totalen.
- Backlinks via DataForSEO ophalen met actieve en verloren links, domeintotalen, ankerteksten, follow-status, rank en waarnemingsdatums.
- API-rapporten en CSV-gegevens zijn beide beschikbaar. Een mislukte aanvraag vervangt het vorige API-rapport niet.

## 0.4.1

- Aparte instellingen voor websites en de Google Search Console-koppeling.
- Google-autorisatie vanuit de browser met een OAuth-webclient.
- Vaste websitekeuze bovenaan, navigatie in de stijl van Home Assistant en versienummer onder HA SEO.

## 0.4.0

- Haal Google Search Console-gegevens per site op met alleen-lezen OAuth. Bekijk totalen, zoekopdrachten, pagina's en cijfers per dag.
- Het hoofdmenu staat links en is op kleine schermen uitklapbaar.

## 0.3.0

- Site-audits voor 12, 25 of 50 URL’s met gegroepeerde en filterbare bevindingen, hersteladviezen, klikdiepte en vergelijking met een eerdere audit.
- Extra controles voor mobiele viewport, HTTPS-bronnen, metadata, hreflang, JSON-LD en metingen van HTML.
- Zoekwoorden en backlinks importeren uit CSV, met lokale momentopnamen, verwijzende hosts en vergelijkingen.
- Uitgebreide regressietests voor crawllimieten, sitemaps, analyses, imports en de HTTP-interface.

## 0.2.0

- Technische site-audit met XML-sitemaps, robotsregels en resultaten per URL.
- Detectie van kapotte interne links, redirectketens en dubbele metadata in de gecontroleerde pagina’s.
- Auditgeschiedenis met behoud van de laatste opgeslagen pagina-audit uit 0.1.0.
