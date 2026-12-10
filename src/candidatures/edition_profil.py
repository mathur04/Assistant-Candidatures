"""Modification du profil depuis la page web : formulaire, CV, profils enregistrés."""
import os
import re
import shutil
from pathlib import Path

import yaml
from pydantic import BaseModel, ValidationError

from candidatures.assistant import MOTS_ALTERNANCE, Reponses, _texte_recherche
from candidatures.config import DOMAINES, Profil, ProfilInvalide, Stage
from candidatures.modeles import Contrat
from candidatures.normalisation import normaliser

MOTS_STAGE = ["stage", "stagiaire"]
EXTENSIONS_CV = {".pdf", ".txt", ".md"}
TAILLE_MAX_CV = 10 * 1024 * 1024
ENTETE = "# Profil modifié depuis la page web (onglet Profil) ; vous pouvez aussi l'éditer ici.\n"


class EditionImpossible(Exception):
    """Le formulaire ou le fichier est invalide (message prêt à afficher)."""


class Formulaire(BaseModel):
    prenom: str = ""
    ville: str = ""
    code_postal: str = ""
    rayon_km: int | None = None
    teletravail: str = "partiel"
    contrats: list[str] = []
    stage_debut: str = ""
    stage_duree: int = 6
    domaines: list[str] = []
    mots_exclus: str = ""
    mots_cles: str = ""
    salaire_min: int | None = None
    recherche: str = ""
    reecrire_recherche: bool = False


def _liste(texte: str) -> list[str]:
    return list(dict.fromkeys(m.strip() for m in re.split(r"[,\n]", texte or "") if m.strip()))


def formulaire_depuis_profil(p: dict) -> Formulaire:
    lieu = p.get("lieu") or {}
    stage = p.get("stage") or {}
    domaines = list(dict.fromkeys(x.get("domaine") for x in p.get("postes", []) if x.get("domaine") in DOMAINES))
    return Formulaire(prenom=p.get("prenom") or "", ville=lieu.get("ville", ""), code_postal=str(lieu.get("code_postal", "")),
                      rayon_km=lieu.get("rayon_km"), teletravail=lieu.get("teletravail", "partiel"),
                      contrats=[str(c) for c in p.get("contrats") or []], stage_debut=stage.get("debut", ""),
                      stage_duree=stage.get("duree_mois", 6), domaines=domaines,
                      mots_exclus=", ".join(p.get("mots_exclus") or []),
                      mots_cles=", ".join(p.get("mots_cles_obligatoires") or []),
                      salaire_min=p.get("salaire_min"), recherche=p.get("recherche") or "")


def appliquer_formulaire(ancien: dict, f: Formulaire, exemple: dict) -> dict:
    """Nouveau profil : les champs du formulaire, le reste (entreprises, CV, postes ajoutés à la main) gardé."""
    if not f.ville.strip():
        raise EditionImpossible("Indiquez votre ville.")
    if not re.fullmatch(r"\d{5}", f.code_postal.strip()):
        raise EditionImpossible("Le code postal doit avoir 5 chiffres.")
    if f.rayon_km is not None and f.rayon_km <= 0:
        raise EditionImpossible("La distance maximale doit être positive (laissez vide pour toute la France).")
    contrats = [c for c in f.contrats if c in Contrat.__members__ and c != "INCONNU"]
    if not contrats:
        raise EditionImpossible("Choisissez au moins un type de contrat.")
    domaines = [d for d in f.domaines if d in DOMAINES]
    if not domaines:
        raise EditionImpossible("Choisissez au moins un domaine.")
    stage = None
    if "STAGE" in contrats:
        try:
            stage = Stage(debut=f.stage_debut.strip(), duree_mois=f.stage_duree)
        except ValidationError:
            raise EditionImpossible("Le début du stage doit être un mois (AAAA-MM) et la durée entre 1 et 12 mois.")
    if f.salaire_min is not None and f.salaire_min < 0:
        raise EditionImpossible("Le salaire minimum doit être positif.")

    anciens_postes = ancien.get("postes") or []
    postes = []
    for d in domaines:
        postes += [p for p in anciens_postes if p.get("domaine") == d] or \
                  [p for p in exemple.get("postes", []) if p.get("domaine") == d]
    postes += [p for p in anciens_postes if p.get("domaine") is None]

    exclus = [m for m in _liste(f.mots_exclus) if normaliser(m) not in MOTS_STAGE]
    if "STAGE" not in contrats:
        exclus += MOTS_STAGE
    lieu = {"ville": f.ville.strip(), "code_postal": f.code_postal.strip(), "rayon_km": f.rayon_km,
            "teletravail": f.teletravail if f.teletravail in ("oui", "non", "partiel") else "partiel"}
    recherche = f.recherche.strip()
    if f.reecrire_recherche or not recherche:
        recherche = _texte_recherche(Reponses(prenom=f.prenom.strip() or "Candidat", ville=lieu["ville"],
                                              code_postal=lieu["code_postal"], rayon_km=f.rayon_km,
                                              contrats=contrats, stage=stage, domaines=domaines, cv_source=None,
                                              moteur="aucun"))
    profil = {**ancien,
              "prenom": f.prenom.strip() or None, "postes": postes, "mots_cles_obligatoires": _liste(f.mots_cles),
              "mots_exclus": exclus, "lieu": lieu, "contrats": contrats,
              "stage": stage.model_dump() if stage else None, "salaire_min": f.salaire_min,
              "cv": ancien.get("cv", exemple.get("cv")), "recherche": recherche}
    try:
        Profil(**profil)
    except ValidationError as e:
        raise EditionImpossible(f"Profil invalide : {e.errors()[0]['msg']}") from e
    return profil


def lire_profil_brut(chemin: Path) -> dict | None:
    return yaml.safe_load(chemin.read_text(encoding="utf-8")) if chemin.exists() else None


def enregistrer_profil(chemin: Path, profil: dict) -> None:
    """Écrit le profil ; la version précédente est gardée dans profil.avant-web.yaml."""
    if chemin.exists():
        shutil.copyfile(chemin, chemin.with_name("profil.avant-web.yaml"))
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(ENTETE + yaml.safe_dump(profil, allow_unicode=True, sort_keys=False, width=110),
                      encoding="utf-8")


def _dossier(chemin: Path) -> Path:
    return chemin.parent / "profils"


def lister_profils(chemin: Path) -> list[str]:
    d = _dossier(chemin)
    return sorted(p.stem for p in d.glob("*.yaml")) if d.is_dir() else []


def sauvegarder_sous(chemin: Path, nom: str) -> str:
    """Copie le profil actuel sous un nom ; renvoie l'identifiant (« Stage été 2027 » → « stage-ete-2027 »)."""
    ident = "-".join(normaliser(nom).split())[:40]
    if not ident:
        raise EditionImpossible("Donnez un nom au profil (lettres ou chiffres).")
    if not chemin.exists():
        raise EditionImpossible("Aucun profil à enregistrer.")
    _dossier(chemin).mkdir(exist_ok=True)
    shutil.copyfile(chemin, _dossier(chemin) / f"{ident}.yaml")
    return ident


def utiliser_profil(chemin: Path, ident: str) -> None:
    source = _dossier(chemin) / f"{ident}.yaml"
    if not re.fullmatch(r"[a-z0-9-]+", ident) or not source.is_file():
        raise EditionImpossible("Profil enregistré introuvable.")
    profil = yaml.safe_load(source.read_text(encoding="utf-8"))
    try:
        Profil(**profil)
    except (ValidationError, TypeError) as e:
        raise EditionImpossible(f"Le profil « {ident} » est invalide.") from e
    enregistrer_profil(chemin, profil)


def remplacer_cv(chemin: Path, nom_fichier: str, contenu: bytes) -> Path:
    """Enregistre le nouveau CV (config/cv.<ext>) s'il est lisible ; sinon l'ancien reste en place."""
    from candidatures.notation import lire_cv

    ext = Path(nom_fichier or "").suffix.lower()
    if ext not in EXTENSIONS_CV:
        raise EditionImpossible("Le CV doit être un fichier PDF ou texte (.txt, .md).")
    if len(contenu) > TAILLE_MAX_CV:
        raise EditionImpossible("Le CV dépasse 10 Mo.")
    cible = chemin.parent / f"cv{ext}"
    temporaire = chemin.parent / f".cv-nouveau{ext}"
    temporaire.write_bytes(contenu)
    try:
        lire_cv(temporaire)
    except ProfilInvalide as e:
        temporaire.unlink(missing_ok=True)
        raise EditionImpossible(f"CV refusé : {e}".replace(str(temporaire), nom_fichier)) from e
    os.replace(temporaire, cible)
    return cible
