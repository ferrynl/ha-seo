# HA SEO

Voeg per site een naam en een openbaar domein of een volledige pagina-URL toe. Een domein zonder schema wordt als HTTPS opgeslagen. Selecteer de site en start een audit. De score is het percentage geslaagde controles op de gekozen pagina. Een onbereikbare pagina krijgt geen score.

De eerste audit controleert HTTP-status, redirects, HTTPS, titel, meta description, H1, canonical, noindex-instructies, taal en alt-attributen. De audit telt unieke links per hostnaam, vraagt robots.txt op en telt de gedeclareerde sitemap-URL’s. De controle gebruikt de opgehaalde HTML. JavaScript wordt niet uitgevoerd, sitemap-XML wordt nog niet ingelezen en een geslaagde controle bevestigt geen indexering door Google.

## Security Center

De app gebruikt de gedeelde Python-core van [Security Center](https://github.com/ferrynl/Security-Center/tree/9f8a30a584a871fce07c5b11c843a3583c7600aa) onder MIT-licentie. Die versie is vastgelegd in de app, zodat er tijdens het starten geen code wordt gedownload. Het diagnosepaneel controleert de Ingress-configuratie, toegang buiten Ingress, wijzigingsverzoeken en databasebestandsrechten. Het JSON-exportbestand bevat alleen de beveiligingsdiagnose. Er is in deze versie geen bron aangesloten voor CVE-scanresultaten.

Home Assistant Ingress is beperkt tot beheerders. Er wordt geen hostpoort gepubliceerd. Uitgaande audits gebruiken HTTP en HTTPS op standaardpoorten. De app controleert openbare DNS-adressen bij elke redirect en maakt rechtstreeks verbinding met een goedgekeurd adres. Sitegegevens en het laatste auditrapport worden in de Home Assistant-appmap opgeslagen en vallen onder de appback-up.
