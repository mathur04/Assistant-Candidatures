"""Sources d'offres d'emploi."""
from typing import Protocol

from candidatures.config import Profil
from candidatures.modeles import Offre


class Source(Protocol):
    nom: str

    def recuperer(self, profil: Profil) -> list[Offre]:
        """Renvoie les offres ; lève une exception en cas d'échec."""
        ...


def requete_poste(intitule: str, profil: Profil) -> str:
    return " ".join([intitule, *profil.mots_cles_obligatoires])


def dedoublonner_par_id(offres: list[Offre]) -> list[Offre]:
    vues: dict[str, Offre] = {}
    for o in offres:
        vues.setdefault(o.source_id, o)
    return list(vues.values())
