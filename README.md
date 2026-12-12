# HA SEO

HA SEO is een lokale SEO-app voor Home Assistant OS. In 0.1.0 Beta kun je openbare sites opslaan en per site één gekozen HTML-pagina controleren.

## Installatie

1. Open in Home Assistant **Instellingen → Apps → App installeren → ⋮ → Repositories**.
2. Voeg `https://github.com/ferrynl/ha-seo` toe.
3. Installeer **HA SEO**, start de app en open de webinterface met een beheerderaccount.
4. Voeg een site toe en klik op **Start SEO-check**. De laatste audit wordt lokaal bewaard bij de site.

[Handleiding](ha_seo/DOCS.md) · [Roadmap](ROADMAP.md)

## Lokaal ontwikkelen

Gebruik Python 3.11 of hoger. Voor de webapp zijn geen externe Python-pakketten nodig.

```sh
python ha_seo/server.py --dev
python -m unittest discover -s tests -v
```

Open http://127.0.0.1:8099 voor de lokale ontwikkelmodus. Deze modus luistert uitsluitend op loopback. Home Assistant gebruikt Supervisor Ingress en de persistente map `/data`.
