# Roadmap HA SEO · december 2026

**Doel op 31 december:** vanuit de centrale Home Assistant-appwinkel kunnen upgraden, een site-audit draaien, Search Console-resultaten in de tijd volgen en backlinkexports vergelijken. Elke bèta heeft een controleerbare teststatus en een changelog.

## Uitgangspunt · 12 december

0.3.0 Beta biedt sitebeheer, een technische audit tot 50 URL’s, prioriteiten en hersteladviezen, auditgeschiedenis, zoekwoord- en backlinkimports en de gedeelde Security Center-diagnose. In 0.4.0 zijn het linkermenu en handmatige Search Console-synchronisatie toegevoegd. Een praktijkcheck met echte Google-data staat nog open.

| Streefperiode | Werkpakket | Klaar wanneer |
| --- | --- | --- |
| 12–16 december | **Testbasis en linkermenu.** Browserflows voor sites, audits, imports en Security Center. Dezelfde containertests op amd64 en arm64. Daarna een vast linkermenu in de navigatiestijl van Home Assistant, met een ingeklapt menu op mobiel. | Desktop en mobiel kunnen alle onderdelen openen. Een upgrade uit 0.3.0 bewaart sites, audits en CSV-gegevens. Beide containerjobs en de browserjob zijn groen. |
| 17–22 december | **Google Search Console.** Alleen-lezen koppeling, property kiezen, handmatig synchroniseren en overzicht per zoekopdracht, pagina en dag. Grafieken voor klikken, vertoningen, CTR en gemiddelde positie. CSV blijft beschikbaar. | Een toegestane Google-property levert echte data op. Verlopen toegang, ontbrekende rechten en tijdelijke API-fouten zijn herkenbaar. Gegevens blijven beschikbaar na een herstart. Een praktijkcheck met een door Ferry geautoriseerde property is nodig. |
| 23–27 december | **Technische audit en backlinks.** Eén overzicht met nieuwe, terugkerende en opgeloste bevindingen binnen de gedeelde crawl. Filters en export per thema. Backlinkverschillen per gelijke bron en periode, met verwijzende hosts en zoekbare ankerteksten. | Twee audits op een testsite tonen aangebrachte en herstelde fouten correct. Twee vergelijkbare backlinkexports tonen nieuwe en ontbrekende rijen. Een onvolledige crawl of export krijgt een duidelijke aanduiding. |
| 28–31 december | **Releasekandidaat.** Praktijkchecks met SpeelgoedPrijs en WC Papier Prijs, verse installatie en upgrade via `ha-apps`, mobiele controle en Security Center-export. | De installatie en upgrade zijn op Home Assistant gecontroleerd. De changelog en handleiding komen overeen met de bèta. Open blokkerende fouten staan vermeld en schuiven de publicatie door. |

## Teststatus per versie

- **Regressie:** crawl en sitemap, HTTP-statussen en tijdslimieten, opslag en migratie, CSV-import, auditgeschiedenis en scheiding tussen sites.
- **Container:** de productiedockerimage bouwen en de HTTP-tests draaien op amd64 en arm64. Uitval van één architectuur is zichtbaar als afzonderlijk resultaat.
- **Browser:** desktop en mobiel door sitebeheer, thematische audit, zoekwoordimport en Security Center. Daarna apart installeren vanuit de centrale appwinkel voor de Home Assistant Ingress-controle.
- **Praktijk:** SpeelgoedPrijs en WC Papier Prijs als openbare voorbeelden. Voor Google-data is toegang tot een geautoriseerde property vereist. Tests gebruiken verder vaste fixtures, zodat een wijziging bij een externe site de testuitslag niet bepaalt.

## Buiten de decemberplanning

Live backlinkdekking, concurrentiedata en dagelijkse zoekwoordposities vereisen een geschikte databron met afspraken over dekking, kosten en limieten. Een eerste automatische backlinkconnector en concurrentievergelijking volgen na die keuze. Core Web Vitals en JavaScript-rendering krijgen een eigen test- en prestatietraject.
