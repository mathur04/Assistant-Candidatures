import httpx
import pytest

from candidatures.geo import Geocodeur, distance_km

LYON_JSON = [{"nom": "Lyon", "code": "69123", "centre": {"coordinates": [4.84, 45.76]}}]


def test_distance_lyon_paris():
    assert 390 < distance_km((45.76, 4.84), (48.86, 2.35)) < 400


def test_commune(conn, respx_mock):
    route = respx_mock.get(url__startswith="https://geo.api.gouv.fr/communes").respond(json=LYON_JSON)
    c = Geocodeur(conn, httpx.Client()).commune("Lyon", "69001")
    assert c.code_insee == "69123" and (c.lat, c.lon) == (45.76, 4.84)
    assert route.calls[0].request.url.params["codePostal"] == "69001"


def test_localiser_utilise_cache(conn, respx_mock):
    route = respx_mock.get(url__startswith="https://geo.api.gouv.fr/communes").respond(json=LYON_JSON)
    g = Geocodeur(conn, httpx.Client())
    assert g.localiser("69 - Lyon") == (45.76, 4.84)
    assert g.localiser("Lyon") == (45.76, 4.84)
    assert route.call_count == 1


def test_localiser_echec_mis_en_cache(conn, respx_mock):
    route = respx_mock.get(url__startswith="https://geo.api.gouv.fr/communes").respond(json=[])
    g = Geocodeur(conn, httpx.Client())
    assert g.localiser("Atlantis") is None
    assert g.localiser("Atlantis") is None
    assert route.call_count == 1


@pytest.mark.parametrize("texte", ["Remote", "France", "Télétravail", "", None, "Full remote"])
def test_localiser_sans_appel(conn, respx_mock, texte):
    assert Geocodeur(conn, httpx.Client()).localiser(texte) is None
    assert respx_mock.calls.call_count == 0


def test_localiser_erreur_reseau_non_cachee(conn, respx_mock):
    respx_mock.get(url__startswith="https://geo.api.gouv.fr/communes").respond(500)
    g = Geocodeur(conn, httpx.Client())
    assert g.localiser("Lyon") is None
    respx_mock.get(url__startswith="https://geo.api.gouv.fr/communes").respond(json=LYON_JSON)
    assert g.localiser("Lyon") == (45.76, 4.84)


def test_localiser_rejette_correspondance_approximative(conn, respx_mock):
    respx_mock.get(url__startswith="https://geo.api.gouv.fr/communes").respond(
        json=[{"nom": "Berling", "code": "57064", "centre": {"coordinates": [7.2, 48.8]}}])
    assert Geocodeur(conn, httpx.Client()).localiser("Berlin, Germany") is None
