import json
from pathlib import Path

import httpx
import pytest

from candidatures.config import EntrepriseSuivie, Lieu, Poste, Profil
from candidatures.modeles import Contrat, Teletravail
from candidatures.sources.ats import SourceATS, detecter_ats

FIX = Path(__file__).parent / "fixtures"


def fx(nom):
    return json.loads((FIX / f"ats_{nom}.json").read_text())


@pytest.fixture
def profil():
    return Profil(postes=[Poste(intitule="développeur python")], lieu=Lieu(ville="Lyon", code_postal="69001"),
                  contrats=[Contrat.CDI], cv=Path("cv"))


@pytest.mark.parametrize("url,attendu", [
    ("https://boards.greenhouse.io/acme", ("greenhouse", "acme")),
    ("https://job-boards.greenhouse.io/acme/jobs/1", ("greenhouse", "acme")),
    ("https://jobs.lever.co/acme", ("lever", "acme")),
    ("https://jobs.eu.lever.co/acme", ("lever-eu", "acme")),
    ("https://jobs.ashbyhq.com/acme", ("ashby", "acme")),
    ("https://apply.workable.com/acme/", ("workable", "acme")),
    ("https://acme.workable.com", ("workable", "acme")),
    ("https://jobs.smartrecruiters.com/Acme1", ("smartrecruiters", "Acme1")),
    ("https://careers.smartrecruiters.com/Acme1", ("smartrecruiters", "Acme1")),
    ("https://www.acme.fr/carrieres", None),
])
def test_detecter_ats(url, attendu):
    assert detecter_ats(url) == attendu


def src(url):
    return SourceATS(EntrepriseSuivie(nom="Acme", url=url), httpx.Client())


def test_url_non_prise_en_charge():
    with pytest.raises(ValueError):
        src("https://www.acme.fr/carrieres")


def test_greenhouse(respx_mock, profil):
    r = respx_mock.get("https://boards-api.greenhouse.io/v1/boards/acme/jobs").respond(json=fx("greenhouse"))
    (o,) = src("https://boards.greenhouse.io/acme").recuperer(profil)
    assert r.calls[0].request.url.params["content"] == "true"
    assert o.source == "ats:Acme" and o.source_id == "111" and o.entreprise == "Acme"
    assert o.url == "https://boards.greenhouse.io/acme/jobs/111" and o.lieu == "Lyon, France"
    assert "<" not in o.description and "full-time" in o.description and o.contrat == Contrat.INCONNU


def test_lever_eu(respx_mock, profil):
    respx_mock.get("https://api.eu.lever.co/v0/postings/acme").respond(json=fx("lever"))
    (o,) = src("https://jobs.eu.lever.co/acme").recuperer(profil)
    assert o.url == "https://jobs.lever.co/acme/abc-1" and o.teletravail == Teletravail.PARTIEL
    assert "Coder" in o.description and o.date_publication.year == 2025


def test_ashby(respx_mock, profil):
    respx_mock.get("https://api.ashbyhq.com/posting-api/job-board/acme").respond(json=fx("ashby"))
    (o,) = src("https://jobs.ashbyhq.com/acme").recuperer(profil)
    assert o.url == "https://jobs.ashbyhq.com/acme/as-1" and o.teletravail == Teletravail.TOTAL
    assert o.contrat == Contrat.CDI and o.description == "Desc ashby"


def test_workable(respx_mock, profil):
    respx_mock.get("https://apply.workable.com/api/v1/widget/accounts/acme").respond(json=fx("workable"))
    (o,) = src("https://apply.workable.com/acme").recuperer(profil)
    assert o.source_id == "W1" and o.lieu == "Lyon, France" and o.description == "Desc workable"


def test_smartrecruiters_description_seulement_si_cible(respx_mock, profil):
    respx_mock.get("https://api.smartrecruiters.com/v1/companies/Acme1/postings").respond(json=fx("smartrecruiters"))
    det1 = respx_mock.get("https://api.smartrecruiters.com/v1/companies/Acme1/postings/sr-1").respond(
        json={"jobAd": {"sections": {"jobDescription": {"text": "<p>Desc SR</p>"}, "qualifications": {"text": "Python"}}}})
    det2 = respx_mock.get("https://api.smartrecruiters.com/v1/companies/Acme1/postings/sr-2").respond(json={})
    offres = src("https://jobs.smartrecruiters.com/Acme1").recuperer(profil)
    assert len(offres) == 2
    o = next(x for x in offres if x.source_id == "sr-1")
    assert o.url == "https://jobs.smartrecruiters.com/Acme1/sr-1" and "Desc SR" in o.description
    assert det1.call_count == 1 and det2.call_count == 0


@pytest.mark.parametrize("texte", ["early-stage startup", "international team", "internal tools", "contractual benefits"])
def test_contrat_pas_de_faux_positif(texte):
    from candidatures.sources.ats import contrat_depuis
    assert contrat_depuis(texte) == Contrat.INCONNU


def test_ashby_champs_null(respx_mock, profil):
    j = fx("ashby")
    j["jobs"][0]["descriptionPlain"] = None
    respx_mock.get("https://api.ashbyhq.com/posting-api/job-board/acme").respond(json=j)
    (o,) = src("https://jobs.ashbyhq.com/acme").recuperer(profil)
    assert o.description == ""
