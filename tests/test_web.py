from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from candidatures.config import Settings
from candidatures.db import (connecter, debut_execution, enregistrer_notation, enregistrer_offre, fin_execution,
                             marquer_filtre, obtenir_offre)
from candidatures.modeles import Notation
from candidatures.web.app import creer_app


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path)


@pytest.fixture
def client(settings, offre):
    c = connecter(settings.chemin_db)
    e = debut_execution(c)
    for sid, score in [("bas", 40), ("haut", 90)]:
        i, _ = enregistrer_offre(c, replace(offre, source_id=sid, intitule=f"Offre {sid}"), None, e)
        marquer_filtre(c, i, [])
        enregistrer_notation(c, i, Notation(score=score, resume=f"Résumé {sid}", points_forts=["PF"], manques=["MQ"]), 0)
    i, _ = enregistrer_offre(c, replace(offre, source_id="attente", intitule="Offre attente"), None, e)
    marquer_filtre(c, i, [])
    i, _ = enregistrer_offre(c, replace(offre, source_id="rej", intitule="Offre rejetée"), None, e)
    marquer_filtre(c, i, ["Intitulé hors cible"])
    fin_execution(c, e, {"par_source": {"france_travail": 4, "adzuna": "Erreur : 401"},
                         "non_prises_en_charge": ["B (https://b.fr)"], "nouvelles": 4, "retenues": 3,
                         "notees": 2, "echecs_notation": 0, "cout_usd": 0.0012, "plafond_atteint": False})
    c.close()
    return TestClient(creer_app(settings))


def test_liste_triee_par_score(client):
    t = client.get("/").text
    assert t.index("Offre haut") < t.index("Offre bas") < t.index("Offre attente")
    assert "en attente de notation" in t and "Offre rejetée" not in t


def test_filtre_score_min(client):
    t = client.get("/?score_min=50").text
    assert "Offre haut" in t and "Offre bas" not in t


def test_filtre_statut(client):
    client.post("/offre/1/statut", data={"statut": "interesse"})
    t = client.get("/?statut=interesse").text
    assert "Offre bas" in t and "Offre haut" not in t


def test_fiche_offre(client):
    t = client.get("/offre/2").text
    assert "Offre haut" in t and "Résumé haut" in t and "PF" in t and "MQ" in t and "https://ft/1" in t


def test_changer_statut(client, settings):
    r = client.post("/offre/1/statut", data={"statut": "interesse"}, follow_redirects=False)
    assert r.status_code == 303
    assert obtenir_offre(connecter(settings.chemin_db), 1)["statut"] == "interesse"


def test_statut_invalide_400(client):
    assert client.post("/offre/1/statut", data={"statut": "nimporte"}).status_code == 400


def test_offre_inexistante_404(client):
    assert client.get("/offre/999").status_code == 404


def test_ecartees(client):
    t = client.get("/ecartees").text
    assert "Offre rejetée" in t and "Intitulé hors cible" in t


def test_page_scan(client):
    t = client.get("/scan").text
    assert "Erreur : 401" in t and "B (https://b.fr)" in t and "france_travail" in t


def test_page_scan_vide(settings):
    assert "Aucun scan" in TestClient(creer_app(settings)).get("/scan").text


def test_lien_javascript_neutralise(settings, offre):
    c = connecter(settings.chemin_db)
    e = debut_execution(c)
    i, _ = enregistrer_offre(c, replace(offre, url="javascript:alert(1)"), None, e)
    c.close()
    assert "javascript:" not in TestClient(creer_app(settings)).get(f"/offre/{i}").text


from candidatures.registre import Categorie, StatutEntreprise, ajouter_entreprise, enregistrer_resultat_scan, obtenir_entreprise


@pytest.fixture
def client_reg(settings):
    c = connecter(settings.chemin_db)
    ajouter_entreprise(c, "Sans URL", None, Categorie.PME, StatutEntreprise.PROPOSEE, "decouverte", raison="Installateur PV à Lyon")
    i = ajouter_entreprise(c, "Suivie SA", "https://s.fr/jobs", Categorie.GRAND_GROUPE, StatutEntreprise.SUIVIE, "liste")
    enregistrer_resultat_scan(c, i, "Erreur : 404")
    ajouter_entreprise(c, "Refusée", None, Categorie.PME, StatutEntreprise.REFUSEE, "decouverte")
    c.close()
    return TestClient(creer_app(settings))


def statut_de(settings, id):
    return obtenir_entreprise(connecter(settings.chemin_db), id)


def test_page_entreprises_sections(client_reg):
    t = client_reg.get("/entreprises").text
    assert "À valider" in t and "Installateur PV à Lyon" in t and "Erreur : 404" in t and "Suivie SA" in t


def test_valider_sans_url_refuse(client_reg):
    r = client_reg.post("/entreprises/1/statut", data={"statut": "suivie"})
    assert r.status_code == 400


def test_valider_avec_url(client_reg, settings):
    r = client_reg.post("/entreprises/1/statut", data={"statut": "suivie", "url_carrieres": "https://x.fr/jobs"},
                        follow_redirects=False)
    assert r.status_code == 303
    e = statut_de(settings, 1)
    assert e["statut"] == "suivie" and e["url_carrieres"] == "https://x.fr/jobs" and e["outil"] == "generique"


def test_url_non_http_refusee(client_reg):
    assert client_reg.post("/entreprises/1/statut", data={"statut": "suivie", "url_carrieres": "javascript:x"}).status_code == 400


def test_refuser_et_pause(client_reg, settings):
    client_reg.post("/entreprises/1/statut", data={"statut": "refusee"})
    client_reg.post("/entreprises/2/statut", data={"statut": "en_pause"})
    assert statut_de(settings, 1)["statut"] == "refusee" and statut_de(settings, 2)["statut"] == "en_pause"


def test_statut_invalide(client_reg):
    assert client_reg.post("/entreprises/2/statut", data={"statut": "nimp"}).status_code == 400


def test_ajout_manuel(client_reg, settings):
    r = client_reg.post("/entreprises", data={"nom": "Nouvelle", "url_carrieres": "https://n.fr/jobs"}, follow_redirects=False)
    assert r.status_code == 303
    e = statut_de(settings, 4)
    assert (e["nom"], e["statut"], e["origine"], e["categorie"]) == ("Nouvelle", "suivie", "manuelle", "pme")


def test_ajout_manuel_doublon(client_reg):
    assert client_reg.post("/entreprises", data={"nom": "Suivie SA", "url_carrieres": "https://z.fr"}).status_code == 400


def test_badge_nouvelle_et_tri_date(client, settings):
    t = client.get("/").text
    assert "nouvelle</span>" in t
    c = connecter(settings.chemin_db)
    c.execute("UPDATE offres SET date_detection='2026-01-01T00:00:00' WHERE intitule='Offre haut'")
    c.commit()
    t = client.get("/?tri=date").text
    assert t.index("Offre bas") < t.index("Offre haut")


@pytest.fixture
def client_infos(settings, offre):
    c = connecter(settings.chemin_db)
    e = debut_execution(c)
    lignes = [("s1", "Stage ingénieur PV", "STAGE", "Lyon", 20000, 24000),
              ("c1", "Ingénieur HTA", "CDI", "Grenoble", 27000, 33000),
              ("c2", "Ingénieur HTA", "CDI", "Nantes", None, None),
              ("i1", "Chargé d'affaires", "INCONNU", None, None, None)]
    for sid, titre, contrat, lieu, smin, smax in lignes:
        i, _ = enregistrer_offre(c, replace(offre, source_id=sid, intitule=titre, contrat=contrat, lieu=lieu,
                                            salaire_min=smin, salaire_max=smax, entreprise="EDF"), None, e)
        marquer_filtre(c, i, [])
        if sid == "i1":
            enregistrer_notation(c, i, Notation(score=50, resume="r", points_forts=[], manques=[], contrat="CDD",
                                                lieu="Brest", salaire="40 k€"), 0)
    c.close()
    return TestClient(creer_app(settings))


def test_carte_affiche_contrat_lieu_salaire(client_infos):
    t = client_infos.get("/").text
    assert "Stage" in t and "Grenoble" in t and "20–24 k€/an" in t
    assert "Brest" in t and "40 k€" in t and "CDD" in t  # complétés par Claude
    assert 'action="/offre/1/statut"' in t  # statut modifiable depuis la liste


def test_offres_identiques_regroupees(client_infos):
    t = client_infos.get("/").text
    assert t.count(">Ingénieur HTA<") == 1 and "Aussi à" in t and "Nantes" in t


def test_filtre_contrat(client_infos):
    t = client_infos.get("/?contrat=STAGE").text
    assert "Stage ingénieur PV" in t and "Ingénieur HTA" not in t
    t = client_infos.get("/?contrat=CDD").text  # contrat relevé par Claude
    assert "Chargé d&#39;affaires" in t and "Stage ingénieur PV" not in t


def test_recherche_par_mot(client_infos):
    t = client_infos.get("/?q=hta").text
    assert "Ingénieur HTA" in t and "Stage ingénieur PV" not in t


def test_fiche_affiche_infos(client_infos):
    t = client_infos.get("/offre/2").text
    assert "27–33 k€/an" in t and "Grenoble" in t and "CDI" in t


# --- Suivi et préparation -------------------------------------------------------------------------------
from datetime import date as _date


def test_postuler_ouvre_le_suivi(client, settings):
    client.post("/offre/1/statut", data={"statut": "postule"})
    o = obtenir_offre(connecter(settings.chemin_db), 1)
    assert o["etape"] == "envoyee" and o["postule_le"] == _date.today().isoformat()
    t = client.get("/candidatures").text
    assert "Offre bas" in t and "Candidature envoyée" in t


def test_changer_etape_et_suivi(client, settings):
    client.post("/offre/1/statut", data={"statut": "postule"})
    assert client.post("/offre/1/etape", data={"etape": "entretien"}, follow_redirects=False).status_code == 303
    client.post("/offre/1/suivi", data={"rappel_le": "2027-01-05", "contact": "Mme Durand", "notes": "Visio"})
    o = obtenir_offre(connecter(settings.chemin_db), 1)
    assert (o["etape"], o["rappel_le"], o["contact"], o["notes"]) == ("entretien", "2027-01-05", "Mme Durand", "Visio")
    t = client.get("/offre/1").text
    assert "Mme Durand" in t and "Entretien" in t and "Candidature envoyée" in t  # journal
    assert client.post("/offre/1/etape", data={"etape": "nimporte"}).status_code == 400
    assert client.post("/offre/1/suivi", data={"rappel_le": "pas-une-date"}).status_code == 400


def test_rappel_echu_dans_la_navigation(client, settings):
    client.post("/offre/1/statut", data={"statut": "postule"})
    client.post("/offre/1/suivi", data={"rappel_le": "2020-01-01", "contact": "", "notes": ""})
    t = client.get("/").text
    assert "Candidatures" in t and 'class="compteur"' in t
    assert "À faire" in client.get("/candidatures").text


def test_ajout_candidature_manuelle_web(client, settings):
    r = client.post("/candidatures", data={"entreprise": "H2 SAS", "intitule": "Ingénieur H2", "url": "https://h2.fr",
                                           "lieu": "Lyon", "contrat": "CDI"}, follow_redirects=False)
    assert r.status_code == 303
    assert "Ingénieur H2" in client.get("/candidatures").text
    assert client.post("/candidatures", data={"entreprise": "X", "intitule": "Y", "url": "javascript:x",
                                              "lieu": "", "contrat": "CDI"}).status_code == 400


def _client_prep(settings, generer):
    return TestClient(creer_app(settings, generer=generer))


def test_preparer_depuis_la_fiche(client, settings, tmp_path, monkeypatch):
    from candidatures.preparation import Texte
    cv = tmp_path / "cv.txt"
    cv.write_text("CV de test")
    profil = tmp_path / "profil.yaml"
    profil.write_text(f"postes: [{{intitule: PV}}]\nlieu: {{ville: Paris, code_postal: '75001'}}\ncontrats: [CDI]\ncv: {cv}\n")
    settings.chemin_profil = profil
    appels = []
    c = _client_prep(settings, lambda invite, systeme: (appels.append(systeme) or (Texte(texte="Madame, Monsieur,\nJe postule."), 0.01)))
    r = c.post("/offre/1/preparer", data={"type": "candidature"}, follow_redirects=False)
    assert r.status_code == 303 and "CV de test" in appels[0]
    t = c.get("/offre/1").text
    assert "Je postule." in t and "Copier" in t and "Régénérer" in t


def test_preparer_sans_claude(client, settings):
    c = _client_prep(settings, None)
    r = c.post("/offre/1/preparer", data={"type": "entretien"})
    assert r.status_code == 200 and "Claude" in r.text
    assert "disabled" in c.get("/offre/1").text


def test_preparer_erreur_affichee(client, settings, tmp_path):
    from candidatures.claude_code import QuotaAtteint
    cv = tmp_path / "cv.txt"
    cv.write_text("CV")
    profil = tmp_path / "profil.yaml"
    profil.write_text(f"postes: [{{intitule: PV}}]\nlieu: {{ville: Paris, code_postal: '75001'}}\ncontrats: [CDI]\ncv: {cv}\n")
    settings.chemin_profil = profil

    def panne(invite, systeme):
        raise QuotaAtteint("limite")
    t = _client_prep(settings, panne).post("/offre/1/preparer", data={"type": "relance"}).text
    assert "Quota Claude atteint" in t


# --- Profil ---------------------------------------------------------------------------------------------
import shutil as _shutil

import yaml as _yaml


@pytest.fixture
def client_profil(settings, tmp_path):
    config = tmp_path / "config"
    config.mkdir()
    _shutil.copyfile("config/profil.exemple.yaml", config / "profil.exemple.yaml")
    (config / "cv.txt").write_text("CV", encoding="utf-8")
    profil = _yaml.safe_load(open("config/profil.exemple.yaml", encoding="utf-8"))
    profil.update(prenom="Alex", cv=str(config / "cv.txt"))
    (config / "profil.yaml").write_text(_yaml.safe_dump(profil, allow_unicode=True), encoding="utf-8")
    settings.chemin_profil = config / "profil.yaml"
    return TestClient(creer_app(settings, generer=None))


def _donnees(**kw):
    d = {"prenom": "Alex", "ville": "Lille", "code_postal": "59000", "rayon_km": "80", "teletravail": "partiel",
         "contrats": ["CDI", "STAGE"], "stage_debut": "2027-04", "stage_duree": "6", "domaines": ["solaire", "hydrogene"],
         "mots_exclus": "alternance", "mots_cles": "", "salaire_min": "", "recherche": "Je cherche du PV."}
    d.update(kw)
    return d


def test_page_profil(client_profil):
    t = client_profil.get("/profil").text
    assert 'value="Alex"' in t and "Hydrogène" in t and "cv.txt" in t and 'aria-current=page' in t


def test_modifier_profil(client_profil, settings):
    r = client_profil.post("/profil", data=_donnees(), follow_redirects=False)
    assert r.status_code == 303
    p = _yaml.safe_load(settings.chemin_profil.read_text(encoding="utf-8"))
    assert p["lieu"]["ville"] == "Lille" and p["lieu"]["rayon_km"] == 80
    assert {x.get("domaine") for x in p["postes"]} == {"solaire", "hydrogene"}
    assert "Profil enregistré" in client_profil.get("/profil?ok=profil").text


def test_modifier_profil_erreur(client_profil, settings):
    avant = settings.chemin_profil.read_text(encoding="utf-8")
    t = client_profil.post("/profil", data=_donnees(code_postal="abc")).text
    assert "code postal" in t and 'value="Lille"' in t  # saisie conservée
    assert settings.chemin_profil.read_text(encoding="utf-8") == avant


def test_remplacer_cv_web(client_profil, settings):
    r = client_profil.post("/profil/cv", files={"fichier": ("mon cv.txt", "Nouveau CV".encode(), "text/plain")},
                           follow_redirects=False)
    assert r.status_code == 303
    p = _yaml.safe_load(settings.chemin_profil.read_text(encoding="utf-8"))
    assert open(p["cv"], encoding="utf-8").read() == "Nouveau CV"
    t = client_profil.post("/profil/cv", files={"fichier": ("cv.docx", b"x", "application/octet-stream")}).text
    assert "PDF" in t


def test_sauvegarder_et_utiliser_profil(client_profil, settings):
    client_profil.post("/profil/sauvegarder", data={"nom": "Stage 2027"})
    client_profil.post("/profil", data=_donnees(ville="Brest", code_postal="29200"))
    assert "stage-2027" in client_profil.get("/profil").text
    client_profil.post("/profil/utiliser", data={"ident": "stage-2027"})
    p = _yaml.safe_load(settings.chemin_profil.read_text(encoding="utf-8"))
    assert p["lieu"]["ville"] == "Paris"
    assert "introuvable" in client_profil.post("/profil/utiliser", data={"ident": "../x"}).text
