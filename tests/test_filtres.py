from pathlib import Path

import pytest

from candidatures.config import Lieu, Poste, Profil
from candidatures.filtres import evaluer, intitule_correspond
from candidatures.modeles import Contrat, Offre, Teletravail

LYON = (45.76, 4.84)
PARIS = (48.86, 2.35)


@pytest.fixture
def profil():
    return Profil(
        postes=[Poste(intitule="développeur python", synonymes=["data engineer"])],
        mots_exclus=["stage"], lieu=Lieu(ville="Lyon", code_postal="69001", rayon_km=30),
        contrats=[Contrat.CDI, Contrat.CDD], salaire_min=40000,
        entreprises_exclues=["Méchante Corp"], cv=Path("cv.pdf"),
    )


def offre(**kw):
    base = dict(source="x", source_id="1", url="u", intitule="Développeur Python", description="d",
                entreprise="ACME", lieu="Lyon", lat=45.75, lon=4.85, contrat=Contrat.CDI)
    base.update(kw)
    return Offre(**base)


def test_intitule_souple(profil):
    assert evaluer(offre(intitule="Développeur Python Senior H/F"), profil, LYON) == []


def test_intitule_synonyme(profil):
    assert evaluer(offre(intitule="Senior Data Engineer"), profil, LYON) == []


def test_intitule_hors_cible(profil):
    assert evaluer(offre(intitule="Comptable"), profil, LYON) == ["Intitulé hors cible"]
    assert not intitule_correspond("Comptable", profil)


def test_contrat_non_recherche(profil):
    assert evaluer(offre(contrat=Contrat.INTERIM), profil, LYON) == ["Contrat INTERIM non recherché"]


def test_contrat_inconnu_passe(profil):
    assert evaluer(offre(contrat=Contrat.INCONNU), profil, LYON) == []


def test_trop_loin(profil):
    r = evaluer(offre(lat=PARIS[0], lon=PARIS[1]), profil, LYON)
    assert len(r) == 1 and r[0].startswith("À ") and "max 30" in r[0]


def test_lieu_inconnu_non_rejete(profil):
    assert evaluer(offre(lieu="France", lat=None, lon=None), profil, LYON) == []


def test_position_profil_inconnue_non_rejete(profil):
    assert evaluer(offre(lat=PARIS[0], lon=PARIS[1]), profil, None) == []


def test_loin_mais_full_remote_retenue(profil):
    assert evaluer(offre(lat=PARIS[0], lon=PARIS[1], teletravail=Teletravail.TOTAL), profil, LYON) == []


def test_loin_full_remote_refuse_si_profil_sans_teletravail(profil):
    profil.lieu.teletravail = "non"
    assert len(evaluer(offre(lat=PARIS[0], lon=PARIS[1], teletravail=Teletravail.TOTAL), profil, LYON)) == 1


def test_mot_exclu(profil):
    assert evaluer(offre(intitule="Stage Développeur Python"), profil, LYON) == ["Mot exclu : stage"]


def test_mot_exclu_mot_entier(profil):
    assert evaluer(offre(intitule="Développeur Python Stagiaire"), profil, LYON) == []


def test_entreprise_exclue(profil):
    assert evaluer(offre(entreprise="MECHANTE CORP"), profil, LYON) == ["Entreprise exclue"]


def test_salaire_trop_bas(profil):
    assert evaluer(offre(salaire_max=35000), profil, LYON) == ["Salaire max 35000 € < minimum"]


def test_salaire_inconnu_passe(profil):
    assert evaluer(offre(salaire_max=None, salaire_min=None), profil, LYON) == []


def test_raisons_cumulees(profil):
    assert len(evaluer(offre(intitule="Comptable", contrat=Contrat.STAGE), profil, LYON)) == 2


from candidatures.filtres import hors_de_france


@pytest.mark.parametrize("lieu", ["Madrid, Spain", "Houston, TX", "Singapore", "Berlin, Allemagne", "Lisboa, PT",
                                  "London, United Kingdom", "Dubai, Émirats arabes unis", "Casablanca, Maroc",
                                  "Madrid, ES, 28001", "Houston, TX, US, 77002"])
def test_hors_de_france(lieu):
    assert hors_de_france(lieu)


@pytest.mark.parametrize("lieu", ["Lyon", "Kourou, Guyane", "Saint-Denis, La Réunion", None, "Remote", "Paris, FR",
                                  "France", "Moutiers (Moutiers, FR, 73600)", "Montpellier, Occitanie",
                                  "Saint-Denis, RE, 97400", "Cayenne, GF, 97300"])
def test_en_france_ou_inconnu(lieu):
    assert not hors_de_france(lieu)


def test_sans_filtre_intitule(profil):
    assert evaluer(offre(intitule="Chargé d'affaires"), profil, LYON, filtre_intitule=False) == []


def test_rayon_none_pas_de_distance(profil):
    profil.lieu.rayon_km = None
    assert evaluer(offre(lat=48.86, lon=2.35), profil, LYON) == []


def test_offre_etrangere_ecartee(profil):
    assert "Hors de France" in evaluer(offre(lieu="Madrid, Spain", lat=None, lon=None), profil, LYON)
