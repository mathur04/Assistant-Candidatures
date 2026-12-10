import sqlite3
from datetime import date

from candidatures.db import SCHEMA, connecter, incrementer_compteur, lire_compteur
from candidatures.registre import (
    Categorie, StatutEntreprise, ajouter_entreprise, changer_statut_entreprise, definir_url_carrieres, domaine,
    enregistrer_resultat_scan, importer_profil, lister_entreprises, noms_connus, synchroniser_grands_groupes,
)


def test_synchro_ajoute_sans_ecraser_statut(conn, tmp_path):
    y = tmp_path / "g.yaml"
    y.write_text("- {nom: Engie, url: 'https://jobs.engie.com', outil: successfactors}\n")
    synchroniser_grands_groupes(conn, y)
    (e,) = lister_entreprises(conn)
    assert e["categorie"] == "grand_groupe" and e["statut"] == "suivie" and e["outil"] == "successfactors"
    changer_statut_entreprise(conn, e["id"], StatutEntreprise.EN_PAUSE)
    synchroniser_grands_groupes(conn, y)
    assert len(lister_entreprises(conn)) == 1 and lister_entreprises(conn)[0]["statut"] == "en_pause"


def test_synchro_fichier_absent(conn, tmp_path):
    synchroniser_grands_groupes(conn, tmp_path / "rien.yaml")
    assert lister_entreprises(conn) == []


def test_doublon_par_nom_normalise(conn):
    assert ajouter_entreprise(conn, "Sun'R", None, Categorie.PME, StatutEntreprise.PROPOSEE, "decouverte")
    assert ajouter_entreprise(conn, "SUN R", None, Categorie.PME, StatutEntreprise.PROPOSEE, "decouverte") is None


def test_doublon_par_domaine_sauf_hebergeur_ats(conn):
    ajouter_entreprise(conn, "A", "https://www.a.fr/jobs", Categorie.PME, StatutEntreprise.SUIVIE, "manuelle")
    assert ajouter_entreprise(conn, "A Energie", None, Categorie.PME, StatutEntreprise.PROPOSEE, "decouverte",
                              site="https://a.fr") is None
    ajouter_entreprise(conn, "B", "https://b.talent-soft.com", Categorie.PME, StatutEntreprise.SUIVIE, "manuelle")
    assert ajouter_entreprise(conn, "C", "https://c.talent-soft.com", Categorie.PME, StatutEntreprise.SUIVIE, "manuelle")


def test_domaine():
    assert domaine("https://www.A.fr/x") == "a.fr" and domaine(None) == ""


def test_statuts_url_resultat(conn):
    i = ajouter_entreprise(conn, "X", None, Categorie.PME, StatutEntreprise.PROPOSEE, "decouverte", raison="PV")
    definir_url_carrieres(conn, i, "https://x.fr/jobs")
    enregistrer_resultat_scan(conn, i, "3 offre(s)", "abc")
    enregistrer_resultat_scan(conn, i, "Inchangée")
    (e,) = lister_entreprises(conn, StatutEntreprise.PROPOSEE)
    assert e["url_carrieres"] == "https://x.fr/jobs" and e["empreinte_page"] == "abc"
    assert e["dernier_resultat"] == "Inchangée" and e["dernier_scan"] and e["raison_decouverte"] == "PV"
    assert noms_connus(conn) == ["X"]


def test_importer_profil(conn):
    from pathlib import Path
    from candidatures.config import EntrepriseSuivie, Lieu, Poste, Profil
    from candidatures.modeles import Contrat
    p = Profil(postes=[Poste(intitule="pv")], lieu=Lieu(ville="L", code_postal="1"), contrats=[Contrat.CDI], cv=Path("c"),
               entreprises_suivies=[EntrepriseSuivie(nom="Z", url="https://z.fr")])
    importer_profil(conn, p)
    importer_profil(conn, p)
    (e,) = lister_entreprises(conn)
    assert (e["nom"], e["origine"], e["statut"], e["categorie"]) == ("Z", "manuelle", "suivie", "pme")


def test_compteurs(conn):
    assert incrementer_compteur(conn, "extractions", date(2026, 12, 1)) == 1
    assert incrementer_compteur(conn, "extractions", date(2026, 12, 1)) == 2
    assert lire_compteur(conn, "extractions", date(2026, 12, 2)) == 0


def test_migration_base_v1_existante(tmp_path):
    chemin = tmp_path / "v1.db"
    c = sqlite3.connect(chemin)
    c.executescript(SCHEMA)
    c.execute("INSERT INTO executions (debut) VALUES ('2026-11-30')")
    c.commit()
    c.close()
    c2 = connecter(chemin)
    assert c2.execute("SELECT COUNT(*) FROM executions").fetchone()[0] == 1
    assert lister_entreprises(c2) == []


def test_migration_ajoute_colonne_emailee_le(tmp_path):
    chemin = tmp_path / "v1a.db"
    c = sqlite3.connect(chemin)
    c.executescript(SCHEMA.replace("    emailee_le TEXT,\n", ""))
    c.close()
    c2 = connecter(chemin)
    cols = [r[1] for r in c2.execute("PRAGMA table_info(offres)")]
    assert "emailee_le" in cols


def test_doublon_sous_domaine_et_forme_juridique(conn):
    ajouter_entreprise(conn, "Sun'R", "https://sunr.fr/jobs", Categorie.PME, StatutEntreprise.REFUSEE, "decouverte")
    assert ajouter_entreprise(conn, "Groupe Sun R", None, Categorie.PME, StatutEntreprise.PROPOSEE, "decouverte",
                              site="https://careers.sunr.fr") is None
    ajouter_entreprise(conn, "Engie", "https://jobs.engie.com", Categorie.GRAND_GROUPE, StatutEntreprise.SUIVIE, "liste")
    assert ajouter_entreprise(conn, "Engie Solutions", None, Categorie.PME, StatutEntreprise.PROPOSEE, "decouverte",
                              site="https://www.engie.com") is None
    ajouter_entreprise(conn, "Voltalia", "https://voltalia-career.talent-soft.com", Categorie.GRAND_GROUPE,
                       StatutEntreprise.SUIVIE, "liste")
    assert ajouter_entreprise(conn, "Voltalia SA", None, Categorie.PME, StatutEntreprise.PROPOSEE, "decouverte") is None
    assert ajouter_entreprise(conn, "SE", None, Categorie.PME, StatutEntreprise.PROPOSEE, "decouverte")


def test_job_boards_partages_jamais_doublon(conn):
    assert ajouter_entreprise(conn, "PME A", "https://www.welcometothejungle.com/fr/companies/a/jobs", Categorie.PME,
                              StatutEntreprise.PROPOSEE, "decouverte")
    assert ajouter_entreprise(conn, "PME B", "https://www.welcometothejungle.com/fr/companies/b/jobs", Categorie.PME,
                              StatutEntreprise.PROPOSEE, "decouverte")
    assert ajouter_entreprise(conn, "PME C", "https://c.recruitee.com", Categorie.PME, StatutEntreprise.PROPOSEE, "decouverte")
    assert ajouter_entreprise(conn, "PME D", "https://d.recruitee.com", Categorie.PME, StatutEntreprise.PROPOSEE, "decouverte")


def test_grands_groupes_yaml_urls_valides():
    from pathlib import Path
    from urllib.parse import urlparse

    import yaml
    for e in yaml.safe_load((Path(__file__).parent.parent / "config" / "grands_groupes.yaml").read_text()):
        u = e["url"]
        assert u.count("://") == 1 and urlparse(u).scheme == "https" and urlparse(u).hostname, u
