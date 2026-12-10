import json
from pathlib import Path

import httpx
import pytest

from candidatures.config import Lieu, Poste, Profil
from candidatures.geo import Commune
from candidatures.modeles import Contrat
from candidatures.sources.france_travail import URL_RECHERCHE, URL_TOKEN, SourceFranceTravail, parse_salaire_ft

FIX = Path(__file__).parent / "fixtures"


class GeoFactice:
    def commune(self, ville, code_postal=None):
        return Commune("Lyon", "69123", 45.76, 4.84)


@pytest.fixture
def profil():
    return Profil(postes=[Poste(intitule="développeur python")], mots_cles_obligatoires=["django"],
                  lieu=Lieu(ville="Lyon", code_postal="69001", rayon_km=20), contrats=[Contrat.CDI], cv=Path("cv"))


def source():
    return SourceFranceTravail("id", "secret", GeoFactice(), httpx.Client())


@pytest.mark.parametrize("libelle,attendu", [
    ("Annuel de 35000.0 Euros à 40000.0 Euros", (35000, 40000)),
    ("Annuel de 38000 Euros", (38000, 38000)),
    ("Mensuel de 2000.0 Euros sur 12 mois", (24000, 24000)),
    ("Mensuel de 2000.0 Euros à 2500.0 Euros sur 13 mois", (26000, 32500)),
    ("Horaire de 11.88 Euros sur 12 mois", (None, None)),
    ("Selon profil", (None, None)),
    (None, (None, None)),
])
def test_parse_salaire(libelle, attendu):
    assert parse_salaire_ft(libelle) == attendu


def test_recuperer_mappe_les_offres(respx_mock, profil):
    tok = respx_mock.post(url__startswith=URL_TOKEN).respond(json=json.loads((FIX / "ft_token.json").read_text()))
    rech = respx_mock.get(url__startswith=URL_RECHERCHE).respond(206, json=json.loads((FIX / "ft_offres.json").read_text()))
    offres = source().recuperer(profil)
    assert tok.call_count == 1
    params = rech.calls[0].request.url.params
    assert params["motsCles"] == "développeur python django"
    assert params["commune"] == "69123" and params["distance"] == "20" and params["range"] == "0-149"
    assert rech.calls[0].request.headers["Authorization"] == "Bearer jeton-test"
    a, b = offres
    assert a.source == "france_travail" and a.source_id == "184ABCD" and a.entreprise == "ACME"
    assert (a.lat, a.lon) == (45.76, 4.85) and a.contrat == Contrat.CDI
    assert (a.salaire_min, a.salaire_max) == (40000, 45000)
    assert a.date_publication.year == 2026
    assert b.entreprise is None and b.contrat == Contrat.INTERIM and b.lat is None
    assert b.url == "https://candidat.francetravail.fr/offres/recherche/detail/184EFGH"


def test_pagination_s_arrete_page_incomplete(respx_mock, profil):
    respx_mock.post(url__startswith=URL_TOKEN).respond(json={"access_token": "t"})
    plein = {"resultats": [dict(json.loads((FIX / "ft_offres.json").read_text())["resultats"][0], id=str(i)) for i in range(150)]}
    rech = respx_mock.get(url__startswith=URL_RECHERCHE).mock(side_effect=[
        httpx.Response(206, json=plein), httpx.Response(206, json={"resultats": [plein["resultats"][0] | {"id": "x"}]})])
    assert len(source().recuperer(profil)) == 151
    assert rech.calls[1].request.url.params["range"] == "150-299"


def test_alternance(respx_mock, profil):
    respx_mock.post(url__startswith=URL_TOKEN).respond(json={"access_token": "t"})
    r = json.loads((FIX / "ft_offres.json").read_text())["resultats"][0] | {"alternance": True, "typeContrat": "CDD"}
    respx_mock.get(url__startswith=URL_RECHERCHE).respond(200, json={"resultats": [r]})
    assert source().recuperer(profil)[0].contrat == Contrat.ALTERNANCE


def test_204_renvoie_liste_vide(respx_mock, profil):
    respx_mock.post(url__startswith=URL_TOKEN).respond(json={"access_token": "t"})
    respx_mock.get(url__startswith=URL_RECHERCHE).respond(204)
    assert source().recuperer(profil) == []


def test_jeton_refuse_leve_erreur(respx_mock, profil):
    respx_mock.post(url__startswith=URL_TOKEN).respond(401)
    with pytest.raises(httpx.HTTPStatusError):
        source().recuperer(profil)
