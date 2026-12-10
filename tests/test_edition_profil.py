from pathlib import Path

import pytest
import yaml

from candidatures.config import Profil
from candidatures.edition_profil import (EditionImpossible, Formulaire, appliquer_formulaire, enregistrer_profil,
                                         formulaire_depuis_profil, lister_profils, remplacer_cv, sauvegarder_sous,
                                         utiliser_profil)

EXEMPLE = yaml.safe_load(Path("config/profil.exemple.yaml").read_text(encoding="utf-8"))
ANCIEN = {"prenom": "Alex", "postes": [p for p in EXEMPLE["postes"] if p["domaine"] in ("solaire", "reseaux")]
          + [{"intitule": "chargé d'affaires PV", "synonymes": []}],
          "mots_cles_obligatoires": ["PVsyst"], "mots_exclus": ["alternance", "senior"],
          "lieu": {"ville": "Lyon", "code_postal": "69001", "rayon_km": 50, "teletravail": "partiel"},
          "contrats": ["CDI", "STAGE"], "stage": {"debut": "2027-04", "duree_mois": 6}, "salaire_min": None,
          "entreprises_suivies": [{"nom": "X", "url": "https://x.fr"}], "entreprises_exclues": ["Y"],
          "cv": "config/cv.pdf", "recherche": "Texte libre."}


def form(**kw):
    base = formulaire_depuis_profil(ANCIEN)
    return base.model_copy(update=kw)


def test_formulaire_depuis_profil():
    f = formulaire_depuis_profil(ANCIEN)
    assert (f.prenom, f.ville, f.rayon_km, f.contrats, f.stage_debut, f.stage_duree) == \
        ("Alex", "Lyon", 50, ["CDI", "STAGE"], "2027-04", 6)
    assert f.domaines == ["solaire", "reseaux"] and f.mots_exclus == "alternance, senior"
    assert f.mots_cles == "PVsyst" and f.recherche == "Texte libre."


def test_appliquer_garde_le_reste_et_postes_perso():
    d = appliquer_formulaire(ANCIEN, form(ville="Paris", code_postal="75001", rayon_km=None, domaines=["solaire", "hydrogene"]),
                             EXEMPLE)
    Profil(**d)
    domaines = [p.get("domaine") for p in d["postes"]]
    assert "reseaux" not in domaines and "hydrogene" in domaines and "solaire" in domaines
    assert {"intitule": "chargé d'affaires PV", "synonymes": []} in d["postes"]  # poste ajouté à la main gardé
    assert d["lieu"] == {"ville": "Paris", "code_postal": "75001", "rayon_km": None, "teletravail": "partiel"}
    assert d["entreprises_suivies"] == ANCIEN["entreprises_suivies"] and d["cv"] == "config/cv.pdf"
    assert d["recherche"] == "Texte libre."


def test_sans_stage_exclut_stage_et_retire_les_dates():
    d = appliquer_formulaire(ANCIEN, form(contrats=["CDI", "CDD"]), EXEMPLE)
    assert d["stage"] is None and "stage" in d["mots_exclus"] and "stagiaire" in d["mots_exclus"]
    d2 = appliquer_formulaire(d, formulaire_depuis_profil(d).model_copy(update={"contrats": ["STAGE"],
                              "stage_debut": "2027-03", "stage_duree": 5}), EXEMPLE)
    assert d2["stage"] == {"debut": "2027-03", "duree_mois": 5} and "stage" not in d2["mots_exclus"]


def test_reecrire_recherche():
    d = appliquer_formulaire(ANCIEN, form(reecrire_recherche=True), EXEMPLE)
    assert "Alex" in d["recherche"] and "Solaire" in d["recherche"] and d["recherche"] != "Texte libre."


@pytest.mark.parametrize("modif, message", [
    ({"ville": " "}, "ville"),
    ({"code_postal": "7500"}, "code postal"),
    ({"contrats": []}, "contrat"),
    ({"domaines": []}, "domaine"),
    ({"contrats": ["STAGE"], "stage_debut": "avril"}, "début du stage"),
    ({"rayon_km": -5}, "distance"),
])
def test_erreurs_claires(modif, message):
    with pytest.raises(EditionImpossible, match=message):
        appliquer_formulaire(ANCIEN, form(**modif), EXEMPLE)


def test_enregistrer_garde_une_copie(tmp_path):
    chemin = tmp_path / "profil.yaml"
    chemin.write_text("ancien: 1\n", encoding="utf-8")
    enregistrer_profil(chemin, ANCIEN)
    assert yaml.safe_load(chemin.read_text(encoding="utf-8"))["prenom"] == "Alex"
    assert (tmp_path / "profil.avant-web.yaml").read_text(encoding="utf-8") == "ancien: 1\n"


def test_profils_sauvegardes(tmp_path):
    chemin = tmp_path / "profil.yaml"
    enregistrer_profil(chemin, ANCIEN)
    assert sauvegarder_sous(chemin, "Stage été 2027") == "stage-ete-2027"
    assert lister_profils(chemin) == ["stage-ete-2027"]
    enregistrer_profil(chemin, {**ANCIEN, "prenom": "Autre"})
    utiliser_profil(chemin, "stage-ete-2027")
    assert yaml.safe_load(chemin.read_text(encoding="utf-8"))["prenom"] == "Alex"
    with pytest.raises(EditionImpossible):
        utiliser_profil(chemin, "../profil")
    with pytest.raises(EditionImpossible):
        sauvegarder_sous(chemin, "  !!  ")


def test_remplacer_cv(tmp_path):
    chemin = tmp_path / "config" / "profil.yaml"
    chemin.parent.mkdir()
    assert remplacer_cv(chemin, "Mon CV.txt", "Ingénieur électronique".encode()) == chemin.parent / "cv.txt"
    with pytest.raises(EditionImpossible, match="PDF"):
        remplacer_cv(chemin, "cv.docx", b"x")
    with pytest.raises(EditionImpossible, match="vide|lisible"):
        remplacer_cv(chemin, "cv.txt", b"   ")
    assert (chemin.parent / "cv.txt").read_text(encoding="utf-8") == "Ingénieur électronique"  # ancien CV gardé
    with pytest.raises(EditionImpossible, match="10 Mo"):
        remplacer_cv(chemin, "cv.pdf", b"x" * (10 * 1024 * 1024 + 1))
