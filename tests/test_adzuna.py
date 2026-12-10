import json
from pathlib import Path

import httpx
import pytest

from candidatures.config import Lieu, Poste, Profil
from candidatures.modeles import Contrat
from candidatures.sources.adzuna import URL_BASE, SourceAdzuna

FIX = Path(__file__).parent / "fixtures"
PAGE = json.loads((FIX / "adzuna_page.json").read_text())


@pytest.fixture
def profil():
    return Profil(postes=[Poste(intitule="développeur python")], lieu=Lieu(ville="Lyon", code_postal="69001", rayon_km=25),
                  contrats=[Contrat.CDI], cv=Path("cv"))


def src():
    return SourceAdzuna("app", "key", httpx.Client())


def test_mapping(respx_mock, profil):
    route = respx_mock.get(url__startswith=URL_BASE).respond(json=PAGE)
    a, b = src().recuperer(profil)
    p = route.calls[0].request.url.params
    assert route.calls[0].request.url.path.endswith("/search/1")
    assert p["what"] == "développeur python" and p["where"] == "Lyon" and p["distance"] == "25"
    assert p["app_id"] == "app" and p["results_per_page"] == "50" and p["max_days_old"] == "3"
    assert a.source == "adzuna" and a.source_id == "4921001" and a.entreprise == "Beta SAS"
    assert a.url == "https://www.adzuna.fr/details/4921001" and a.lieu == "Lyon, Rhône"
    assert (a.salaire_min, a.salaire_max) == (42000, 48001) and a.contrat == Contrat.CDI
    assert (a.lat, a.lon) == (45.75, 4.83)
    assert (b.salaire_min, b.salaire_max) == (None, None)  # salaire prédit ignoré
    assert b.contrat == Contrat.CDD and b.lat is None


def test_pagination(respx_mock, profil):
    plein = {"results": [dict(PAGE["results"][0], id=str(i)) for i in range(50)]}
    route = respx_mock.get(url__startswith=URL_BASE).mock(side_effect=[
        httpx.Response(200, json=plein), httpx.Response(200, json={"results": []})])
    assert len(src().recuperer(profil)) == 50
    assert route.call_count == 2 and route.calls[1].request.url.path.endswith("/search/2")


def test_401_leve(respx_mock, profil):
    respx_mock.get(url__startswith=URL_BASE).respond(401)
    with pytest.raises(httpx.HTTPStatusError):
        src().recuperer(profil)


def test_champs_null(respx_mock, profil):
    page = {"results": [dict(PAGE["results"][0], title=None, description=None)]}
    respx_mock.get(url__startswith=URL_BASE).respond(json=page)
    (o,) = src().recuperer(profil)
    assert o.intitule == "" and o.description == ""
