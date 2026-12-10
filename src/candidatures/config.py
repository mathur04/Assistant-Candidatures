"""Chargement de la configuration (.env) et du profil (YAML)."""
import os
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

import yaml
from dotenv import dotenv_values
from pydantic import BaseModel, Field, ValidationError

from candidatures.modeles import Contrat


def dossier_donnees(systeme: str = sys.platform, env: Mapping[str, str] = os.environ) -> Path:
    """Dossier des données (base, journaux) : hors du dossier du projet, propre à chaque système."""
    if systeme == "win32":
        base = Path(env["LOCALAPPDATA"]) if env.get("LOCALAPPDATA") else Path.home() / "AppData" / "Local"
        return base / "assistant-candidatures"
    return Path.home() / "Library" / "Application Support" / "assistant-candidatures"


DATA_DIR_DEFAUT = dossier_donnees()


class ProfilInvalide(Exception):
    """Le profil ou le CV est absent ou invalide."""


class Settings(BaseModel):
    ft_client_id: str | None = None
    ft_client_secret: str | None = None
    adzuna_app_id: str | None = None
    adzuna_app_key: str | None = None
    anthropic_api_key: str | None = None
    smtp_user: str | None = None
    smtp_app_password: str | None = None
    email_dest: str | None = None
    email_actif: bool = True
    modele_ia: str = "claude-haiku-5-5"
    plafond_notations: int = 150
    plafond_extractions: int = 60
    modele_decouverte: str = "claude-sonnet-5-5"
    modele_preparation: str = "claude-sonnet-5-5"
    moteur_ia: Literal["api", "abonnement", "aucun"] = "api"
    claude_bin: str | None = None
    seuil_email: int = 70
    port: int = 8765
    data_dir: Path = DATA_DIR_DEFAUT
    chemin_profil: Path = Path("config/profil.yaml")
    chemin_grands_groupes: Path = Path("config/grands_groupes.yaml")

    @property
    def chemin_db(self) -> Path:
        return self.data_dir / "candidatures.db"


def charger_settings(env_file: Path | None = Path(".env")) -> Settings:
    valeurs: dict[str, str] = {}
    if env_file is not None and env_file.exists():
        valeurs.update({k: v for k, v in dotenv_values(env_file).items() if v is not None})
    valeurs.update(os.environ)
    donnees = {}
    for champ in Settings.model_fields:
        v = valeurs.get(champ.upper())
        if v not in (None, ""):
            donnees[champ] = v
    settings = Settings(**donnees)
    settings.data_dir = settings.data_dir.expanduser()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    (settings.data_dir / "logs").mkdir(exist_ok=True)
    return settings


# Domaines du MS Manageur Énergies Nouvelles (modules B1 à B3), plus l'électronique embarquée.
DOMAINES: dict[str, str] = {
    "eolien_hydrolien": "Éolien et hydrolien",
    "solaire": "Solaire photovoltaïque et thermique",
    "hydrogene": "Hydrogène",
    "nucleaire": "Nucléaire",
    "reseaux": "Réseaux électriques (transport, distribution)",
    "stockage": "Stockage d'énergie et services système",
    "smart_grids_flexibilite": "Smart grids, flexibilité, multi-énergies",
    "efficacite_energetique": "Efficacité énergétique et maîtrise de la consommation",
    "management_energie": "Management de l'énergie et gestion de projets",
    "electronique_embarquee": "Électronique et systèmes embarqués",
}


class Poste(BaseModel):
    intitule: str
    synonymes: list[str] = []
    domaine: str | None = None


class Stage(BaseModel):
    debut: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")  # AAAA-MM
    duree_mois: int = Field(ge=1, le=12)


class Lieu(BaseModel):
    ville: str
    code_postal: str
    rayon_km: int | None = 30  # None = aucune limite de distance
    teletravail: Literal["oui", "non", "partiel"] = "partiel"


class EntrepriseSuivie(BaseModel):
    nom: str
    url: str


class Profil(BaseModel):
    prenom: str | None = None
    postes: list[Poste] = Field(min_length=1)
    mots_cles_obligatoires: list[str] = []
    mots_exclus: list[str] = []
    lieu: Lieu
    contrats: list[Contrat] = Field(min_length=1)
    salaire_min: int | None = None
    entreprises_suivies: list[EntrepriseSuivie] = []
    entreprises_exclues: list[str] = []
    cv: Path
    recherche: str = ""
    stage: Stage | None = None


def charger_profil(chemin: Path) -> Profil:
    if not chemin.exists():
        raise ProfilInvalide(f"Profil introuvable : {chemin}. Copiez config/profil.exemple.yaml vers {chemin}.")
    try:
        donnees = yaml.safe_load(chemin.read_text(encoding="utf-8")) or {}
        return Profil(**donnees)
    except (yaml.YAMLError, ValidationError, TypeError) as e:
        raise ProfilInvalide(f"Profil invalide ({chemin}) : {e}") from e
