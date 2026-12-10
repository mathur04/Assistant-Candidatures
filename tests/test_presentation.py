import json
from datetime import datetime

from candidatures.web.presentation import il_y_a, infos, paragraphes, regrouper


def ligne(id=1, intitule="Ingénieur HTA F/H", entreprise="EDF", lieu=None, contrat="INCONNU",
          smin=None, smax=None, notation=None, **kw):
    return {"id": id, "intitule": intitule, "entreprise": entreprise, "lieu": lieu, "contrat": contrat,
            "salaire_min": smin, "salaire_max": smax, "notation_json": json.dumps(notation) if notation else None, **kw}


def test_infos_depuis_colonnes():
    i = infos(ligne(lieu="Grenoble", contrat="CDD", smin=27000, smax=33000))
    assert i == {"contrat": "CDD", "contrat_cle": "CDD", "lieu": "Grenoble", "salaire": "27–33 k€/an"}


def test_infos_salaire_unique_et_libelles():
    i = infos(ligne(contrat="STAGE", smin=45000, smax=45000))
    assert i["contrat"] == "Stage" and i["salaire"] == "45 k€/an"
    assert infos(ligne(smin=45500))["salaire"] == "45,5 k€/an"


def test_infos_complete_par_claude():
    i = infos(ligne(notation={"score": 5, "resume": "r", "points_forts": [], "manques": [],
                              "contrat": "stage", "lieu": "Lyon", "salaire": "1 300 €/mois"}))
    assert i == {"contrat": "Stage", "contrat_cle": "STAGE", "lieu": "Lyon", "salaire": "1 300 €/mois"}


def test_infos_rien_connu_et_ancienne_notation():
    i = infos(ligne(notation={"score": 5, "resume": "r", "points_forts": [], "manques": []}))
    assert i == {"contrat": None, "contrat_cle": None, "lieu": None, "salaire": None}


def test_infos_colonne_prime_sur_claude():
    i = infos(ligne(contrat="CDI", lieu="Paris", notation={"contrat": "CDD", "lieu": "Lyon"}))
    assert i["contrat"] == "CDI" and i["lieu"] == "Paris"


def test_regrouper_meme_intitule_et_entreprise():
    offres = [ligne(1, lieu="Lyon"), ligne(2, intitule="Autre poste"), ligne(3, intitule="Ingénieur HTA H/F", lieu="Nantes"),
              ligne(4, entreprise="Engie")]
    cartes = regrouper(offres)
    assert [c["offre"]["id"] for c in cartes] == [1, 2, 4]
    assert [a["id"] for a in cartes[0]["autres"]] == [3] and cartes[0]["autres_lieux"] == ["Nantes"]
    assert cartes[1]["autres"] == []


def test_il_y_a():
    maintenant = datetime(2026, 12, 10, 18, 0)
    assert il_y_a("2026-12-10T08:00:00", maintenant) == "aujourd'hui"
    assert il_y_a("2026-12-09T20:00:00", maintenant) == "hier"
    assert il_y_a("2026-12-05T08:00:00", maintenant) == "il y a 5 jours"
    assert il_y_a("2026-10-01T08:00:00", maintenant) == "le 01/10/2026"
    assert il_y_a(None, maintenant) == ""


def test_paragraphes():
    texte = "Titre :\n\n\n\n Ligne 1 \n   \nLigne 2\r\n\r\n\r\nFin"
    assert paragraphes(texte) == ["Titre :", "Ligne 1", "Ligne 2", "Fin"]
    assert paragraphes(None) == []


def test_lieu_casse_harmonisee():
    assert infos(ligne(lieu="nimes"))["lieu"] == "Nimes"
    assert infos(ligne(lieu="TOURS"))["lieu"] == "Tours"
    assert infos(ligne(lieu="CHALON SUR SAONE"))["lieu"] == "Chalon sur Saone"
    assert infos(ligne(lieu="La Garenne-Colombes, FR, 92250"))["lieu"] == "La Garenne-Colombes, FR, 92250"
