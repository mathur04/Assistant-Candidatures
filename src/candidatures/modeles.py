"""Modèles de données partagés."""
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel


class Contrat(StrEnum):
    CDI = "CDI"
    CDD = "CDD"
    INTERIM = "INTERIM"
    ALTERNANCE = "ALTERNANCE"
    STAGE = "STAGE"
    FREELANCE = "FREELANCE"
    INCONNU = "INCONNU"


class Teletravail(StrEnum):
    AUCUN = "AUCUN"
    PARTIEL = "PARTIEL"
    TOTAL = "TOTAL"
    INCONNU = "INCONNU"


class Statut(StrEnum):
    NOUVELLE = "nouvelle"
    INTERESSE = "interesse"
    IGNOREE = "ignoree"
    POSTULE = "postule"


@dataclass
class Offre:
    source: str
    source_id: str
    url: str
    intitule: str
    description: str
    entreprise: str | None = None
    lieu: str | None = None
    lat: float | None = None
    lon: float | None = None
    contrat: Contrat = Contrat.INCONNU
    salaire_min: int | None = None
    salaire_max: int | None = None
    teletravail: Teletravail = Teletravail.INCONNU
    date_publication: datetime | None = None


class Notation(BaseModel):
    score: int
    resume: str
    points_forts: list[str]
    manques: list[str]
    # Lus par Claude dans l'offre quand la source ne les donne pas (affichage seulement).
    contrat: str | None = None
    lieu: str | None = None
    salaire: str | None = None
