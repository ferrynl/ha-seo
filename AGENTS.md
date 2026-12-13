# HA SEO

## Releases

- Controleer de geslaagde CI-runs voor de te publiceren commit, inclusief de desktop- en mobiele browsertests en de containers voor amd64 en arm64.
- Publiceer bij iedere HA SEO-release de map `ha_seo/` ook in `ferrynl/ha-apps` op `main`, met dezelfde versie en dezelfde appbestanden als in de geteste broncommit. Gebruik de bestaande synchronisatie of werk de centrale map direct bij.
- Controleer op `ferrynl/ha-apps` dat `ha_seo/config.yaml` de nieuwe versie bevat en dat de gewijzigde appbestanden overeenkomen met de bron. Meld de release daarna als beschikbaar in de Home Assistant-appwinkel.
