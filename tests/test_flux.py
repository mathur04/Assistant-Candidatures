from pathlib import Path

import httpx
import pytest

from candidatures.config import Lieu, Poste, Profil
from candidatures.modeles import Contrat
from candidatures.sources.ats import SourceATS, detecter_outil
from candidatures.config import EntrepriseSuivie
from candidatures.sources.flux import SourceSuccessFactors, SourceTalentsoft

FIX = Path(__file__).parent / "fixtures" / "v2"


@pytest.fixture
def profil():
    return Profil(postes=[Poste(intitule="photovoltaïque", synonymes=["solaire", "PV"])],
                  lieu=Lieu(ville="Melun", code_postal="77000", rayon_km=None), contrats=[Contrat.CDI], cv=Path("c"))


def test_talentsoft_fixture_reelle(respx_mock, profil):
    route = respx_mock.get(url__startswith="https://voltalia-career.talent-soft.com/handlers/offerRss.ashx").respond(
        content=(FIX / "talentsoft_voltalia.xml").read_bytes())
    offres = SourceTalentsoft("Voltalia", "https://voltalia-career.talent-soft.com", httpx.Client()).recuperer(profil)
    assert route.calls[0].request.url.params["LCID"] == "1036"
    assert len(offres) == 20
    o = offres[0]
    assert o.source == "ent:Voltalia" and o.source_id == "2905" and o.intitule == "Responsable Trésorerie H/F"
    assert o.entreprise == "Voltalia" and "Garanties" in o.description and "<" not in o.description
    assert o.date_publication.year == 2026
    assert offres[1].intitule == "Gestionnaire d'actifs H/F"


def test_successfactors_fixture_reelle(respx_mock, profil):
    route = respx_mock.get(url__startswith="https://jobs.engie.com/services/rss/job/").respond(
        content=(FIX / "successfactors_engie.xml").read_bytes())
    offres = SourceSuccessFactors("Engie", "https://jobs.engie.com", httpx.Client()).recuperer(profil)
    assert route.call_count == 3
    assert [c.request.url.params["keywords"] for c in route.calls] == ["photovoltaïque", "solaire", "PV"]
    assert len(offres) == 14  # même réponse pour les 3 termes → dédoublonnée
    o = offres[0]
    assert o.intitule == "Cheffe / Chef de chantier électricité bâtiment (F/H)"
    assert o.lieu == "Moutiers, FR, 73600" and o.source_id == "1359841855" and o.source == "ent:Engie"
    assert offres[1].intitule == "Electrotechnicien.ne (F/H)" and offres[1].lieu == "Bouc Bel Air, FR, 13320"


def test_source_ats_nom_source():
    s = SourceATS(EntrepriseSuivie(nom="A", url="https://jobs.lever.co/a"), httpx.Client(), nom_source="ent:A")
    assert s.nom == "ent:A"
    assert SourceATS(EntrepriseSuivie(nom="A", url="https://jobs.lever.co/a"), httpx.Client()).nom == "ats:A"


@pytest.mark.parametrize("url,outil", [
    ("https://voltalia-career.talent-soft.com", "talentsoft"), ("https://jobs.lever.co/x", "lever"),
    ("https://www.welcometothejungle.com/fr/companies/x/jobs", "non_pris_en_charge"),
    ("https://fr.indeed.com/cmp/x", "non_pris_en_charge"), ("https://www.linkedin.com/company/x/jobs", "non_pris_en_charge"),
    ("https://www.hellowork.com/fr-fr/entreprises/x", "non_pris_en_charge"), ("https://www.apec.fr/x", "non_pris_en_charge"),
    ("https://www.sunr.fr/recrutement", "generique"), (None, "non_pris_en_charge"), ("", "non_pris_en_charge")])
def test_detecter_outil(url, outil):
    assert detecter_outil(url) == outil
