# HA SEO

HA SEO is een lokale SEO-app voor Home Assistant OS. In 0.3.0 Beta kun je openbare sites lokaal beheren, één pagina controleren of een technische site-audit starten. Zoekwoord- en backlinkrapporten kun je uit CSV importeren.

## Installatie

1. Open in Home Assistant **Instellingen → Apps → App installeren → ⋮ → Repositories**.
2. Voeg `https://github.com/ferrynl/ha-seo` toe.
3. Installeer **HA SEO**, start de app en open de webinterface met een beheerderaccount.
4. Voeg een site toe en kies **Pagina-audit** of **Site-audit**. Open **Auditgeschiedenis** om eerdere rapporten te bekijken.

[Handleiding](ha_seo/DOCS.md) · [Roadmap](ROADMAP.md)

## Lokaal ontwikkelen

Gebruik Python 3.11 of hoger. Voor de webapp zijn geen externe Python-pakketten nodig.

```sh
python ha_seo/server.py --dev
python -m unittest discover -s tests -v
```

Open http://127.0.0.1:8099 voor de lokale ontwikkelmodus. Deze modus luistert uitsluitend op loopback. Home Assistant gebruikt Supervisor Ingress en de persistente map `/data`.
