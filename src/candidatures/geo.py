"""Géocodage des communes françaises (geo.api.gouv.fr) avec cache, et distances."""
import logging
import math
from typing import NamedTuple

import httpx

from candidatures.db import geo_cache_get, geo_cache_set
from candidatures.normalisation import extraire_ville, normaliser

log = logging.getLogger(__name__)

URL_COMMUNES = "https://geo.api.gouv.fr/communes"
_NON_LOCALISABLES = {"", "france", "remote", "teletravail", "full remote", "anywhere", "europe", "monde"}


class Commune(NamedTuple):
    nom: str
    code_insee: str
    lat: float
    lon: float


def distance_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


class Geocodeur:
    def __init__(self, conn, http: httpx.Client):
        self.conn = conn
        self.http = http

    def commune(self, ville: str, code_postal: str | None = None) -> Commune | None:
        params = {"nom": ville, "fields": "nom,code,centre,population", "boost": "population", "limit": 1}
        if code_postal:
            params["codePostal"] = code_postal
        r = self.http.get(URL_COMMUNES, params=params, timeout=15)
        r.raise_for_status()
        resultats = r.json()
        if not resultats:
            return None
        c = resultats[0]
        lon, lat = c["centre"]["coordinates"]
        return Commune(c["nom"], c["code"], lat, lon)

    def localiser(self, texte_lieu: str | None) -> tuple[float, float] | None:
        ville = extraire_ville(texte_lieu)
        if ville in _NON_LOCALISABLES:
            return None
        cache = geo_cache_get(self.conn, ville)
        if cache == "inconnu":
            return None
        if cache is not None:
            return cache
        try:
            c = self.commune(ville)
        except (httpx.HTTPError, ValueError, KeyError) as e:
            log.warning("Géocodage impossible pour %r : %s", ville, e)
            return None  # erreur réseau : pas de mise en cache, on réessaiera
        if c is not None and normaliser(c.nom) != ville:
            c = None  # correspondance approximative (ex. « Berlin » → « Berling ») : refusée
        coords = (c.lat, c.lon) if c else None
        geo_cache_set(self.conn, ville, coords)
        return coords
