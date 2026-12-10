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


def _rss(*items):
    corps = "".join(f"<item><title>{t}</title><link>https://edfrecrute.edf.fr/offre?idOffre={i}</link>"
                    f"<description>d</description></item>" for i, t in items)
    return f"<rss><channel>{corps}</channel></rss>".encode()


def test_edf_flux_par_filiale_et_specialite(respx_mock, profil):
    """Le flux général d'EDF ne donne que les 20 dernières offres du groupe : on lit aussi un flux par filiale."""
    from candidatures.sources.flux import FLUX_TALENTSOFT
    pages = {"": _rss(("1", "2026-1 - Ingénieur réseaux F/H")),
             "Rss_SalaryRange=35961": _rss(("2", "2026-2 - Chargé d'affaires éolien F/H")),
             "Rss_SalaryRange=33360": _rss(("1", "2026-1 - Ingénieur réseaux F/H")),
             "Rss_Specialisation=35007": _rss(("3", "FRA-REC-2026-28545 - Ingénieur nucléaire F/H"))}

    def repondre(requete):
        cle = "&".join(f"{k}={v}" for k, v in requete.url.params.items() if k != "LCID")
        return httpx.Response(200, content=pages.get(cle, _rss()))
    route = respx_mock.get(url__startswith="https://edfrecrute.edf.fr/handlers/offerRss.ashx").mock(side_effect=repondre)
    offres = SourceTalentsoft("EDF", "https://edfrecrute.edf.fr", httpx.Client()).recuperer(profil)
    assert route.call_count == 1 + len(FLUX_TALENTSOFT["edfrecrute.edf.fr"])
    par_id = {o.source_id: o for o in offres}
    assert set(par_id) == {"1", "2", "3"}
    assert par_id["2"].entreprise == "EDF power solutions" and par_id["1"].entreprise == "Enedis"
    assert par_id["3"].entreprise == "EDF" and par_id["3"].intitule == "Ingénieur nucléaire F/H"


def test_talentsoft_autre_site_un_seul_flux(respx_mock, profil):
    route = respx_mock.get(url__startswith="https://x.talent-soft.com/").respond(content=_rss(("9", "Poste")))
    SourceTalentsoft("X", "https://x.talent-soft.com", httpx.Client()).recuperer(profil)
    assert route.call_count == 1


def test_talentsoft_flux_secondaire_en_erreur_ignore(respx_mock, profil):
    def repondre(requete):
        if "Rss_" in str(requete.url):
            return httpx.Response(500)
        return httpx.Response(200, content=_rss(("1", "2026-1 - Poste")))
    respx_mock.get(url__startswith="https://edfrecrute.edf.fr/").mock(side_effect=repondre)
    assert len(SourceTalentsoft("EDF", "https://edfrecrute.edf.fr", httpx.Client()).recuperer(profil)) == 1
