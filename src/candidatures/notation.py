"""Notation des offres par Claude (API Anthropic, sortie structurée)."""
import logging
from pathlib import Path

import anthropic
import pydantic
from pydantic import BaseModel
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from candidatures.config import Profil, ProfilInvalide
from candidatures.modeles import Notation

log = logging.getLogger(__name__)

# Prix en $ par million de tokens : (entrée, sortie)
PRIX = {"claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.0, 10.0)}


class NotationImpossible(Exception):
    """L'IA n'a pas pu noter l'offre ; elle sera retentée au prochain scan."""


def lire_cv(chemin: Path) -> str:
    if not chemin.exists():
        raise ProfilInvalide(f"CV introuvable : {chemin}")
    if chemin.suffix.lower() == ".pdf":
        try:
            texte = "\n".join(p.extract_text() or "" for p in PdfReader(chemin, strict=False).pages)
        except PdfReadError as e:
            raise ProfilInvalide(f"CV illisible ({chemin}) : {e}") from e
    else:
        texte = chemin.read_text(encoding="utf-8")
    if not texte.strip():
        raise ProfilInvalide(f"Le CV ne contient aucun texte lisible : {chemin}")
    return texte


def _section_stage(profil: Profil) -> str:
    if profil.stage is None:
        return ""
    return f"""
## Stage recherché
Début : {profil.stage.debut}, durée : {profil.stage.duree_mois} mois. Pour une offre de stage, baisse fortement \
la note si les dates ou la durée sont incompatibles. Ne tiens pas compte de ces dates pour un CDI ou un CDD.
"""


def construire_systeme(profil: Profil, cv_texte: str) -> str:
    postes = "\n".join(f"- {p.intitule}" + (f" (ou : {', '.join(p.synonymes)})" if p.synonymes else "")
                       for p in profil.postes)
    return f"""Tu aides un candidat à trier des offres d'emploi. Pour chaque offre, tu notes de 0 à 100 \
son adéquation avec le candidat décrit ci-dessous.

Consignes :
- 90-100 : offre idéale ; 70-89 : très pertinente ; 40-69 : partiellement ; moins de 40 : peu pertinente.
- Tiens compte des postes visés, du CV, des préférences et des mots-clés importants.
- `resume` : une seule phrase, en français.
- `points_forts` et `manques` : 0 à 4 éléments courts chacun, en français.
- N'invente aucune information absente de l'offre ; si une information manque (salaire, télétravail…), ne la compte ni pour ni contre.
- `contrat`, `lieu`, `salaire` : recopie ce que l'offre indique (intitulé ou texte), sinon null.
  `contrat` vaut CDI, CDD, STAGE, ALTERNANCE, INTERIM ou FREELANCE ; `lieu` est une ville ou une région courte ;
  `salaire` est un texte court tel qu'écrit (ex. « 45-55 k€/an », « 1 300 €/mois »).

## Postes visés
{postes}

## Mots-clés importants
{", ".join(profil.mots_cles_obligatoires) or "aucun"}

## Lieu et contrats
{profil.lieu.ville}, rayon {profil.lieu.rayon_km} km, télétravail : {profil.lieu.teletravail}. \
Contrats : {", ".join(str(c) for c in profil.contrats)}. \
Salaire minimum : {f"{profil.salaire_min} € brut/an" if profil.salaire_min else "non précisé"}.

## Ce que le candidat cherche
{profil.recherche or "non précisé"}
{_section_stage(profil)}
## CV
{cv_texte}
"""


def _formater_offre(o) -> str:
    salaire = "non précisé"
    if o["salaire_min"] or o["salaire_max"]:
        salaire = f"{o['salaire_min'] or '?'} – {o['salaire_max'] or '?'} € brut/an"
    return f"""Note cette offre.

Intitulé : {o['intitule']}
Entreprise : {o['entreprise'] or 'non communiquée'}
Lieu : {o['lieu'] or 'non précisé'}
Contrat : {o['contrat']}
Télétravail : {o['teletravail']}
Salaire : {salaire}

Description :
{o['description'] or '(aucune description)'}"""


def cout_usd(usage, modele: str) -> float:
    if modele not in PRIX:
        log.warning("Prix inconnu pour le modèle %s : coût compté à 0", modele)
        return 0.0
    p_in, p_out = PRIX[modele]
    entree = (usage.input_tokens or 0) + (getattr(usage, "cache_read_input_tokens", 0) or 0) \
        + (getattr(usage, "cache_creation_input_tokens", 0) or 0)
    return (entree * p_in + (usage.output_tokens or 0) * p_out) / 1_000_000


def noter_offre(client: anthropic.Anthropic, modele: str, systeme: str, offre) -> tuple[Notation, float]:
    try:
        r = client.messages.parse(
            model=modele, max_tokens=1024,
            system=[{"type": "text", "text": systeme, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": _formater_offre(offre)}],
            output_format=Notation,
        )
    except anthropic.APIError as e:
        raise NotationImpossible(f"Erreur de l'API Claude : {e}") from e
    except pydantic.ValidationError as e:
        raise NotationImpossible(f"Réponse de Claude invalide : {e.error_count()} erreur(s)") from e
    if r.stop_reason == "refusal":
        raise NotationImpossible("Claude a refusé de noter cette offre")
    if r.parsed_output is None:
        raise NotationImpossible(f"Réponse inexploitable (arrêt : {r.stop_reason})")
    n = r.parsed_output
    n.score = max(0, min(100, n.score))
    return n, cout_usd(r.usage, modele)


class NoteOffre(BaseModel):
    id: int
    score: int
    resume: str
    points_forts: list[str]
    manques: list[str]
    contrat: str | None = None
    lieu: str | None = None
    salaire: str | None = None


class NotesLot(BaseModel):
    notes: list[NoteOffre]


def _invite_lot(offres) -> str:
    blocs = "\n\n".join(f"### Offre id : {o['id']}\n" + _formater_offre(o).removeprefix("Note cette offre.\n\n")
                        for o in offres)
    return (f"Note chacune des {len(offres)} offres ci-dessous. Renvoie une note par offre, "
            f"avec exactement son id.\n\n{blocs}")


def noter_lot_claude_code(modele: str, systeme: str, offres: list, appeler=None) -> dict[int, tuple[Notation, float]]:
    """Note un lot d'offres en un seul appel Claude Code ; les offres oubliées restent non notées."""
    if appeler is None:
        from candidatures.claude_code import appeler
    lot, cout = appeler(_invite_lot(offres), systeme, NotesLot, modele)
    ids = {o["id"] for o in offres}
    retenues = [n for n in lot.notes if n.id in ids]
    part = cout / len(retenues) if retenues else 0.0
    return {n.id: (Notation(score=max(0, min(100, n.score)), resume=n.resume, points_forts=n.points_forts,
                            manques=n.manques, contrat=n.contrat, lieu=n.lieu, salaire=n.salaire), part)
            for n in retenues}
