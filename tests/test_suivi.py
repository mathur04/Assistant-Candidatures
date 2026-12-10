from dataclasses import replace
from datetime import date

import pytest

from candidatures.db import changer_statut, enregistrer_offre, marquer_filtre, obtenir_offre
from candidatures.modeles import Statut
from candidatures.suivi import (Etape, ajouter_candidature_manuelle, changer_etape, evenements, lister_candidatures,
                                mettre_a_jour_suivi, nb_rappels, ouvrir_suivi)

J = date(2026, 12, 10)


@pytest.fixture
def ids(conn, offre):
    r = []
    for sid in ("a", "b", "c"):
        i, _ = enregistrer_offre(conn, replace(offre, source_id=sid, intitule=f"Poste {sid}"), None, 1)
        marquer_filtre(conn, i, [])
        r.append(i)
    return r


def test_ouvrir_suivi(conn, ids):
    ouvrir_suivi(conn, ids[0], J)
    o = obtenir_offre(conn, ids[0])
    assert (o["statut"], o["etape"], o["postule_le"], o["rappel_le"]) == ("postule", "envoyee", "2026-12-10", "2026-12-17")
    assert [e["texte"] for e in evenements(conn, ids[0])] == ["Candidature envoyée"]


def test_ouvrir_suivi_deux_fois_ne_reinitialise_pas(conn, ids):
    ouvrir_suivi(conn, ids[0], J)
    changer_etape(conn, ids[0], Etape.ENTRETIEN, J)
    ouvrir_suivi(conn, ids[0], date(2026, 12, 20))
    o = obtenir_offre(conn, ids[0])
    assert o["etape"] == "entretien" and o["postule_le"] == "2026-12-10"


def test_relance_repousse_le_rappel_et_etape_finale_l_efface(conn, ids):
    ouvrir_suivi(conn, ids[0], J)
    changer_etape(conn, ids[0], Etape.RELANCEE, date(2026, 12, 18))
    assert obtenir_offre(conn, ids[0])["rappel_le"] == "2026-12-25"
    changer_etape(conn, ids[0], Etape.REFUS, date(2026, 12, 30))
    assert obtenir_offre(conn, ids[0])["rappel_le"] is None
    assert [e["texte"] for e in evenements(conn, ids[0])] == ["Candidature envoyée", "Relancée", "Refusée"]


def test_changer_etape_ouvre_le_suivi_si_besoin(conn, ids):
    changer_etape(conn, ids[1], Etape.ENTRETIEN, J)
    o = obtenir_offre(conn, ids[1])
    assert o["statut"] == "postule" and o["postule_le"] == "2026-12-10" and o["etape"] == "entretien"


def test_mettre_a_jour_suivi(conn, ids):
    ouvrir_suivi(conn, ids[0], J)
    mettre_a_jour_suivi(conn, ids[0], rappel_le=date(2027, 1, 5), contact="Mme Durand, RH", notes="Appel prévu")
    o = obtenir_offre(conn, ids[0])
    assert (o["rappel_le"], o["contact"], o["notes"]) == ("2027-01-05", "Mme Durand, RH", "Appel prévu")
    mettre_a_jour_suivi(conn, ids[0], rappel_le=None, contact="", notes="")
    o = obtenir_offre(conn, ids[0])
    assert o["rappel_le"] is None and o["contact"] is None and o["notes"] is None


def test_lister_candidatures_et_rappels(conn, ids):
    ouvrir_suivi(conn, ids[0], date(2026, 12, 1))   # rappel le 8 : échu
    ouvrir_suivi(conn, ids[1], J)                   # rappel le 17 : en cours
    ouvrir_suivi(conn, ids[2], J)
    changer_etape(conn, ids[2], Etape.OFFRE, J)     # terminée
    l = lister_candidatures(conn, J)
    assert [o["id"] for o in l["a_faire"]] == [ids[0]]
    assert [o["id"] for o in l["en_cours"]] == [ids[1]]
    assert [o["id"] for o in l["terminees"]] == [ids[2]]
    assert nb_rappels(conn, J) == 1 and nb_rappels(conn, date(2026, 12, 17)) == 2


def test_statut_postule_hors_suivi_reste_visible(conn, ids):
    changer_statut(conn, ids[0], Statut.POSTULE)  # ancienne offre passée en « Postulé » avant le suivi
    assert [o["id"] for o in lister_candidatures(conn, J)["en_cours"]] == [ids[0]]


def test_candidature_manuelle(conn):
    i = ajouter_candidature_manuelle(conn, entreprise="Hydrogène SAS", intitule="Ingénieur H2", url="https://h2.fr/job",
                                     lieu="Lyon", contrat="CDI", aujourd_hui=J)
    o = obtenir_offre(conn, i)
    assert (o["source"], o["entreprise"], o["statut"], o["etape"], o["etat_filtre"]) == \
        ("manuelle", "Hydrogène SAS", "postule", "envoyee", "retenue")
    assert ajouter_candidature_manuelle(conn, "X", "Y", "", None, "INCONNU", J) != i


def test_candidature_manuelle_non_notee(conn):
    from candidatures.db import offres_a_noter
    ajouter_candidature_manuelle(conn, "X", "Y", "", None, "INCONNU", J)
    assert offres_a_noter(conn, 10) == []
