"""Assistant `candidatures configurer` : crée config/profil.yaml et .env en posant quelques questions."""
import re
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Literal

import yaml
from dotenv import dotenv_values
from pydantic import BaseModel

from candidatures.claude_code import binaire_claude
from candidatures.config import DOMAINES, Profil, Stage
from candidatures.modeles import Contrat

MOTS_ALTERNANCE = ["alternance", "alternant", "apprenti", "apprentissage"]
CHOIX_CONTRATS = {"1": [Contrat.STAGE], "2": [Contrat.CDI, Contrat.CDD], "3": [Contrat.CDI, Contrat.CDD, Contrat.STAGE]}
CHOIX_MOTEURS = {"1": "abonnement", "2": "api", "3": "aucun"}
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
        "novembre", "décembre"]


class ConfigurationAbandonnee(Exception):
    """L'entrée clavier s'est fermée avant la fin des questions."""


class Reponses(BaseModel):
    prenom: str
    ville: str
    code_postal: str
    rayon_km: int | None
    contrats: list[Contrat]
    stage: Stage | None
    domaines: list[str]
    cv_source: Path | None  # None = garder le CV déjà en place
    moteur: Literal["api", "abonnement", "aucun"]
    cle_api: str | None = None


def _texte_recherche(r: Reponses) -> str:
    domaines = ", ".join(DOMAINES[d] for d in r.domaines)
    stage = ""
    if r.stage:
        annee, mois = r.stage.debut.split("-")
        stage = f"un stage de {r.stage.duree_mois} mois à partir de {MOIS[int(mois) - 1]} {annee}"
    emploi = "un premier emploi (CDI ou CDD)" if Contrat.CDI in r.contrats or Contrat.CDD in r.contrats else ""
    cible = " ou ".join(x for x in (stage, emploi) if x) or "un poste"
    zone = "Mobile partout en France." if r.rayon_km is None else f"Autour de {r.ville} ({r.rayon_km} km)."
    return (f"{r.prenom}, apprenant du Mastère Spécialisé Manageur Énergies Nouvelles (ENSAM). "
            f"Je cherche {cible} d'ingénieur dans les énergies nouvelles. Domaines, par ordre de priorité : "
            f"{domaines}. Profil junior. {zone}")


def construire_profil(r: Reponses, exemple: dict, ancien: dict | None) -> dict:
    ancien = ancien or {}
    postes = [p for d in r.domaines for p in exemple["postes"] if p.get("domaine") == d]
    exclus = MOTS_ALTERNANCE + ([] if Contrat.STAGE in r.contrats else ["stage", "stagiaire"])
    cv = f"config/cv{r.cv_source.suffix.lower()}" if r.cv_source else ancien.get("cv", exemple.get("cv"))
    teletravail = (ancien.get("lieu") or {}).get("teletravail", "partiel")
    return {
        "prenom": r.prenom,
        "postes": postes,
        "mots_cles_obligatoires": ancien.get("mots_cles_obligatoires", []),
        "mots_exclus": exclus,
        "lieu": {"ville": r.ville, "code_postal": r.code_postal, "rayon_km": r.rayon_km, "teletravail": teletravail},
        "contrats": [str(c) for c in r.contrats],
        "stage": r.stage.model_dump() if r.stage else None,
        "salaire_min": ancien.get("salaire_min"),
        "entreprises_suivies": ancien.get("entreprises_suivies", []),
        "entreprises_exclues": ancien.get("entreprises_exclues", []),
        "cv": cv,
        "recherche": _texte_recherche(r),
    }


def reponses_depuis_profil(profil: dict, env: dict) -> Reponses:
    domaines = list(dict.fromkeys(p.get("domaine") for p in profil.get("postes", []) if p.get("domaine") in DOMAINES))
    lieu = profil.get("lieu") or {}
    return Reponses(prenom=profil.get("prenom") or "", ville=lieu.get("ville", ""),
                    code_postal=str(lieu.get("code_postal", "")), rayon_km=lieu.get("rayon_km"),
                    contrats=profil.get("contrats") or [Contrat.CDI, Contrat.CDD, Contrat.STAGE],
                    stage=profil.get("stage"), domaines=domaines or list(DOMAINES), cv_source=None,
                    moteur=env.get("MOTEUR_IA") or "abonnement", cle_api=env.get("ANTHROPIC_API_KEY") or None)


def ecrire_env(chemin: Path, r: Reponses) -> None:
    valeurs = {"MOTEUR_IA": r.moteur, "EMAIL_ACTIF": "false"}
    if r.moteur == "api" and r.cle_api:
        valeurs["ANTHROPIC_API_KEY"] = r.cle_api
    lignes = chemin.read_text(encoding="utf-8").splitlines() if chemin.exists() else []
    sortie = []
    for ligne in lignes:
        cle = ligne.split("=", 1)[0].strip()
        if not ligne.lstrip().startswith("#") and cle in valeurs:
            sortie.append(f"{cle}={valeurs.pop(cle)}")
        else:
            sortie.append(ligne)
    sortie += [f"{k}={v}" for k, v in valeurs.items()]
    chemin.write_text("\n".join(sortie) + "\n", encoding="utf-8")


def _chemin_saisi(texte: str) -> Path:
    """Chemin tapé ou glissé dans le terminal : guillemets et espaces échappés retirés."""
    texte = texte.strip().strip("'\"").replace("\\ ", " ")
    return Path(texte).expanduser()


def poser_questions(demander: Callable[[str], str] = input, afficher: Callable[..., None] = print,
                    defauts: Reponses | None = None, cv_existant: bool = False) -> Reponses:
    def question(texte: str, defaut: str | None, valider: Callable[[str], object]):
        suffixe = f" [{defaut}]" if defaut not in (None, "") else ""
        while True:
            try:
                saisie = demander(f"{texte}{suffixe} : ").strip()
            except EOFError as e:
                raise ConfigurationAbandonnee("Configuration interrompue (entrée clavier fermée).") from e
            if not saisie and defaut not in (None, ""):
                saisie = defaut
            try:
                return valider(saisie)
            except (ValueError, KeyError) as e:
                afficher(f"  Réponse non valide : {e}")

    def non_vide(s):
        if not s:
            raise ValueError("réponse obligatoire")
        return s

    def code_postal(s):
        if not re.fullmatch(r"\d{5}|2[AB]\d{3}", s):
            raise ValueError("5 chiffres attendus, par exemple 59000")
        return s

    def rayon(s):
        if s.lower() in ("", "0", "france", "toute la france"):
            return None
        if not s.isdigit():
            raise ValueError("un nombre de km, ou Entrée pour toute la France")
        return int(s)

    def debut(s):
        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", s):
            raise ValueError("format AAAA-MM, par exemple 2027-04")
        return s

    def duree(s):
        if not s.isdigit() or not 1 <= int(s) <= 12:
            raise ValueError("entre 1 et 12 mois")
        return int(s)

    cles = list(DOMAINES)

    def domaines(s):
        if not s:
            return cles
        numeros = [n for n in re.split(r"[,\s]+", s) if n]
        if not all(n.isdigit() and 1 <= int(n) <= len(cles) for n in numeros):
            raise ValueError(f"numéros entre 1 et {len(cles)}")
        return list(dict.fromkeys(cles[int(n) - 1] for n in numeros))

    def cv(s):
        if not s and cv_existant:
            return None
        chemin = _chemin_saisi(non_vide(s))
        if not chemin.is_file():
            raise ValueError(f"fichier introuvable : {chemin}")
        return chemin

    d = defauts
    afficher("Configuration de l'Assistant Candidatures (Entrée = valeur entre crochets).")
    prenom = question("1. Votre prénom", d and d.prenom, non_vide)
    ville = question("2. Votre ville", d and d.ville, non_vide)
    cp = question("3. Son code postal", d and d.code_postal, code_postal)
    rayon_defaut = (str(d.rayon_km) if d.rayon_km is not None else "") if d else ""
    rayon_km = question("4. Distance maximale en km (Entrée = toute la France)", rayon_defaut, rayon)
    afficher("5. Vous cherchez : 1 = un stage, 2 = un CDI/CDD, 3 = les deux")
    choix_defaut = next((k for k, v in CHOIX_CONTRATS.items() if d and set(v) == set(d.contrats)), "3")
    contrats = question("   Votre choix", choix_defaut, lambda s: CHOIX_CONTRATS[s])
    stage = None
    if Contrat.STAGE in contrats:
        mois = question("6. Début du stage (AAAA-MM)", d.stage.debut if d and d.stage else "2027-04", debut)
        nb = question("7. Durée du stage en mois", str(d.stage.duree_mois) if d and d.stage else "6", duree)
        stage = Stage(debut=mois, duree_mois=nb)
    afficher("8. Domaines qui vous intéressent, par ordre de priorité :")
    for i, cle in enumerate(cles, 1):
        afficher(f"   {i:>2}. {DOMAINES[cle]}")
    dom_defaut = ", ".join(str(cles.index(x) + 1) for x in d.domaines) if d else ""
    choix_domaines = question("   Numéros séparés par des virgules (Entrée = tous)", dom_defaut, domaines)
    cv_source = question("9. Chemin de votre CV (PDF ou texte ; vous pouvez glisser le fichier ici)"
                         + (" — Entrée = garder le CV actuel" if cv_existant else ""), None, cv)
    afficher("10. Claude : 1 = mon abonnement Claude (recommandé), 2 = une clé API, 3 = sans Claude (pas de notes)")
    moteur_defaut = next((k for k, v in CHOIX_MOTEURS.items() if d and v == d.moteur), "1")
    moteur = question("    Votre choix", moteur_defaut, lambda s: CHOIX_MOTEURS[s])
    cle = d.cle_api if d else None
    if moteur == "api":
        cle = question("    Clé API Anthropic (sk-ant-…)", cle, non_vide)
    return Reponses(prenom=prenom, ville=ville, code_postal=cp, rayon_km=rayon_km, contrats=contrats, stage=stage,
                    domaines=choix_domaines, cv_source=cv_source, moteur=moteur, cle_api=cle)


def commande_configurer(projet: Path, demander: Callable[[str], str] = input,
                        afficher: Callable[..., None] = print) -> int:
    config = projet / "config"
    chemin_profil, chemin_env = config / "profil.yaml", projet / ".env"
    exemple = yaml.safe_load((config / "profil.exemple.yaml").read_text(encoding="utf-8"))
    ancien = yaml.safe_load(chemin_profil.read_text(encoding="utf-8")) if chemin_profil.exists() else None
    env = {k: v for k, v in dotenv_values(chemin_env).items() if v} if chemin_env.exists() else {}
    defauts = reponses_depuis_profil(ancien, env) if ancien else None
    cv_existant = bool(ancien and (projet / str(ancien.get("cv", ""))).is_file())
    try:
        r = poser_questions(demander, afficher, defauts, cv_existant)
    except ConfigurationAbandonnee as e:
        afficher(f"Erreur : {e} Relancez `candidatures configurer` dans un terminal.")
        return 1
    profil = construire_profil(r, exemple, ancien)
    Profil(**profil)  # garde-fou : le fichier écrit doit être valide
    if r.cv_source:
        shutil.copyfile(r.cv_source, projet / profil["cv"])
    chemin_profil.write_text("# Profil créé par `candidatures configurer` ; vous pouvez l'éditer.\n"
                             + yaml.safe_dump(profil, allow_unicode=True, sort_keys=False, width=110),
                             encoding="utf-8")
    if not chemin_env.exists() and (projet / ".env.exemple").exists():
        shutil.copyfile(projet / ".env.exemple", chemin_env)
    ecrire_env(chemin_env, r)
    afficher(f"Profil enregistré : {chemin_profil}")
    if r.moteur == "abonnement":
        if binaire_claude(env.get("CLAUDE_BIN")) is None:
            afficher("Claude Code n'est pas installé : voir le README, section « Installer Claude Code ».")
        afficher("Si ce n'est pas déjà fait, connectez-vous à Claude : tapez `claude`, puis /login, puis /exit.")
    afficher("Dernière étape : `uv run candidatures installer` (scans automatiques et page web).")
    return 0
