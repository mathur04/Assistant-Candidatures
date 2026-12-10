from dataclasses import replace
from datetime import date

from candidatures.db import (
    changer_statut, debut_execution, derniere_execution, enregistrer_notation,
    enregistrer_offre, fin_execution, geo_cache_get, geo_cache_set, lister_ecartees,
    lister_offres, marquer_filtre, nb_notations_du_jour, obtenir_offre,
    offres_a_noter, offres_pour_email, urls_offre,
)
from candidatures.modeles import Notation, Statut


def N(score):
    return Notation(score=score, resume="r", points_forts=["a"], manques=[])


def test_meme_source_meme_id_pas_de_doublon(conn, offre):
    e = debut_execution(conn)
    id1, n1 = enregistrer_offre(conn, offre, "h1", e)
    id2, n2 = enregistrer_offre(conn, replace(offre, intitule="Modifié"), "h1", e)
    assert (id1, n1, n2) == (id2, True, False)
    assert obtenir_offre(conn, id1)["intitule"] == "Modifié"


def test_empreinte_identique_rattache_doublon(conn, offre):
    e = debut_execution(conn)
    id1, _ = enregistrer_offre(conn, offre, "h1", e)
    marquer_filtre(conn, id1, [])
    id2, nouvelle = enregistrer_offre(conn, replace(offre, source="adzuna", source_id="z9", url="https://z"), "h1", e)
    assert id2 == id1 and not nouvelle
    assert len(urls_offre(conn, id1)) == 2
    assert len(lister_offres(conn)) == 1


def test_empreinte_none_jamais_fusionnee(conn, offre):
    e = debut_execution(conn)
    id1, _ = enregistrer_offre(conn, offre, None, e)
    id2, n = enregistrer_offre(conn, replace(offre, source_id="2"), None, e)
    assert id1 != id2 and n


def test_offres_a_noter_exclut_ecartees_et_notees(conn, offre):
    e = debut_execution(conn)
    a, _ = enregistrer_offre(conn, offre, None, e)
    b, _ = enregistrer_offre(conn, replace(offre, source_id="2"), None, e)
    c, _ = enregistrer_offre(conn, replace(offre, source_id="3"), None, e)
    marquer_filtre(conn, a, ["Intitulé hors cible"])
    marquer_filtre(conn, b, [])
    marquer_filtre(conn, c, [])
    enregistrer_notation(conn, b, N(80), 0.001)
    assert [r["id"] for r in offres_a_noter(conn, 10)] == [c]
    assert [r["id"] for r in lister_ecartees(conn)] == [a]
    assert "Intitulé hors cible" in lister_ecartees(conn)[0]["raisons_rejet"]


def test_nb_notations_du_jour(conn, offre):
    e = debut_execution(conn)
    a, _ = enregistrer_offre(conn, offre, None, e)
    marquer_filtre(conn, a, [])
    enregistrer_notation(conn, a, N(50), 0.0)
    assert nb_notations_du_jour(conn, date.today()) == 1


def test_lister_offres_tri_et_filtres(conn, offre):
    e = debut_execution(conn)
    ids = []
    for i, s in enumerate([40, 90, None]):
        x, _ = enregistrer_offre(conn, replace(offre, source_id=str(i)), None, e)
        marquer_filtre(conn, x, [])
        if s is not None:
            enregistrer_notation(conn, x, N(s), 0.0)
        ids.append(x)
    assert [r["id"] for r in lister_offres(conn)] == [ids[1], ids[0], ids[2]]
    assert [r["id"] for r in lister_offres(conn, score_min=50)] == [ids[1]]
    changer_statut(conn, ids[0], Statut.INTERESSE)
    assert [r["id"] for r in lister_offres(conn, statut=Statut.INTERESSE)] == [ids[0]]


def test_offres_pour_email_non_encore_envoyees(conn, offre):
    e1 = debut_execution(conn)
    a, _ = enregistrer_offre(conn, offre, None, e1)
    marquer_filtre(conn, a, [])
    enregistrer_notation(conn, a, N(90), 0.0)
    e2 = debut_execution(conn)
    b, _ = enregistrer_offre(conn, replace(offre, source_id="2"), None, e2)
    marquer_filtre(conn, b, [])
    enregistrer_notation(conn, b, N(75), 0.0)
    from candidatures.db import marquer_emailees
    marquer_emailees(conn, [a])
    assert [r["id"] for r in offres_pour_email(conn, 70)] == [b]
    assert offres_pour_email(conn, 80) == []


def test_executions(conn):
    assert derniere_execution(conn) is None
    e = debut_execution(conn)
    fin_execution(conn, e, {"nouvelles": 3})
    assert derniere_execution(conn)["id"] == e


def test_geo_cache(conn):
    assert geo_cache_get(conn, "lyon") is None
    geo_cache_set(conn, "lyon", (45.7, 4.8))
    geo_cache_set(conn, "nulle part", None)
    assert geo_cache_get(conn, "lyon") == (45.7, 4.8)
    assert geo_cache_get(conn, "nulle part") == "inconnu"
