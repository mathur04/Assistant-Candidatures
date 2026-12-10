"""Préparation d'une candidature par Claude, à la demande : lettre, entretien, relance."""
import json
from datetime import date, datetime
from enum import StrEnum
from typing import Callable

from pydantic import BaseModel

from candidatures.config import Profil, Settings


class TypePreparation(StrEnum):
    CANDIDATURE = "candidature"
    ENTRETIEN = "entretien"
    RELANCE = "relance"


LIBELLES_PREPARATION = {TypePreparation.CANDIDATURE: "Préparer ma candidature",
                        TypePreparation.ENTRETIEN: "Préparer l'entretien",
                        TypePreparation.RELANCE: "Rédiger une relance"}
TITRES_PREPARATION = {TypePreparation.CANDIDATURE: "Lettre et message de candidature",
                      TypePreparation.ENTRETIEN: "Préparation de l'entretien",
                      TypePreparation.RELANCE: "Courriel de relance"}

_MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
         "novembre", "décembre"]

_CONSIGNES = {
    TypePreparation.CANDIDATURE: """Prépare la candidature à cette offre, en quatre parties titrées :
1. Lettre de motivation (250 à 350 mots, ton professionnel et direct, sans formules creuses) : pourquoi cette
   entreprise, ce que le candidat apporte en s'appuyant sur 2 ou 3 éléments précis du CV, conclusion.
2. Message court d'accompagnement (5 lignes au plus), pour un courriel ou LinkedIn.
3. Éléments du CV à mettre en avant pour cette offre (3 à 5 puces).
4. Mots-clés de l'offre à reprendre dans le CV ou la lettre.""",
    TypePreparation.ENTRETIEN: """Prépare l'entretien pour cette offre, en cinq parties titrées :
1. Présentation en une minute, adaptée à ce poste.
2. 8 questions probables (techniques et RH), chacune avec une piste de réponse tirée du CV.
3. Les points faibles de la candidature (voir l'analyse) et comment les aborder honnêtement.
4. Ce qu'il faut réviser ou vérifier sur l'entreprise et le métier avant l'entretien.
5. 5 questions pertinentes à poser au recruteur.""",
    TypePreparation.RELANCE: """Rédige un courriel de relance pour cette candidature : objet, puis 6 à 10 lignes,
poli et concret (rappeler le poste et la date de candidature, redire en une phrase l'intérêt et un atout,
proposer un échange). Ajoute ensuite une variante plus courte pour LinkedIn.""",
}


class Texte(BaseModel):
    texte: str


class PreparationImpossible(Exception):
    """Claude n'a pas pu rédiger la préparation (message prêt à afficher)."""


def _date_fr(iso: str | None) -> str | None:
    return datetime.fromisoformat(iso).strftime("%d/%m/%Y") if iso else None


def _systeme(profil: Profil, cv: str) -> str:
    stage = ""
    if profil.stage is not None:
        annee, mois = profil.stage.debut.split("-")
        stage = (f"\nIl cherche aussi un stage de {profil.stage.duree_mois} mois à partir de "
                 f"{_MOIS[int(mois) - 1]} {annee}.")
    return f"""Tu aides {profil.prenom or "un candidat"} à préparer ses candidatures. Tu écris en français.

Règles :
- N'invente aucune expérience, compétence, diplôme ou chiffre absent du CV. S'il manque une information
  (nom du recruteur, détail à préciser), écris « [à compléter] ».
- Appuie-toi sur des éléments précis du CV et de l'offre, pas sur des généralités.
- Texte brut, sans Markdown : titres de partie sur leur propre ligne, puces avec « - ».

## Ce que cherche le candidat
{profil.recherche or "non précisé"}{stage}

## CV
{cv}
"""


def construire_invite(type_: TypePreparation, o, profil: Profil, cv: str) -> tuple[str, str]:
    """(consigne système, invite) pour préparer `type_` sur l'offre `o` (ligne de la base)."""
    try:
        n = json.loads(o["notation_json"]) if o["notation_json"] else {}
    except ValueError:
        n = {}
    analyse = ""
    if n:
        analyse = (f"\n## Analyse de l'offre par rapport au CV\nRésumé : {n.get('resume', '')}\n"
                   f"Points forts : {', '.join(n.get('points_forts') or []) or 'aucun'}\n"
                   f"Points faibles : {', '.join(n.get('manques') or []) or 'aucun'}\n")
    suivi = []
    if o["postule_le"]:
        suivi.append(f"Candidature envoyée le {_date_fr(o['postule_le'])}")
    if o["contact"]:
        suivi.append(f"Contact : {o['contact']}")
    if o["notes"]:
        suivi.append(f"Notes du candidat : {o['notes']}")
    bloc_suivi = ("\n## Suivi\n" + "\n".join(suivi) + "\n") if suivi else ""
    description = o["description"] or "(pas de description : appuie-toi sur l'intitulé et l'entreprise)"
    invite = f"""{_CONSIGNES[type_]}

## Offre
Intitulé : {o['intitule']}
Entreprise : {o['entreprise'] or 'non communiquée'}
Lieu : {o['lieu'] or 'non précisé'}
Contrat : {o['contrat']}
Lien : {o['url'] or 'aucun'}

{description}
{analyse}{bloc_suivi}"""
    return _systeme(profil, cv), invite


def preparer(conn, id: int, type_: TypePreparation, profil: Profil, cv: str,
             generer: Callable[[str, str], tuple[Texte, float]]) -> str:
    """Rédige la préparation, l'enregistre (en remplaçant la précédente du même type) et la renvoie."""
    from candidatures.claude_code import ClaudeCodeIndisponible, QuotaAtteint

    o = conn.execute("SELECT * FROM offres WHERE id=?", (id,)).fetchone()
    if o is None:
        raise PreparationImpossible("Offre introuvable")
    systeme, invite = construire_invite(type_, o, profil, cv)
    try:
        resultat, cout = generer(invite, systeme)
    except QuotaAtteint as e:
        raise PreparationImpossible(f"Quota Claude atteint : réessayez plus tard ({e})") from e
    except ClaudeCodeIndisponible as e:
        raise PreparationImpossible(str(e)) from e
    except Exception as e:  # erreur de l'API ou réponse invalide
        raise PreparationImpossible(f"Claude n'a pas pu répondre : {e}") from e
    texte = resultat.texte.strip()
    if not texte:
        raise PreparationImpossible("Claude a renvoyé un texte vide : réessayez")
    conn.execute("INSERT INTO preparations (offre_id, type, texte, cree_le, cout_usd) VALUES (?, ?, ?, ?, ?) "
                 "ON CONFLICT(offre_id, type) DO UPDATE SET texte=excluded.texte, cree_le=excluded.cree_le, "
                 "cout_usd=excluded.cout_usd",
                 (id, type_.value, texte, datetime.now().isoformat(timespec="seconds"), cout))
    conn.commit()
    return texte


def obtenir_preparations(conn, id: int) -> dict:
    return {r["type"]: r for r in conn.execute("SELECT * FROM preparations WHERE offre_id=?", (id,))}


def generateur(settings: Settings) -> Callable[[str, str], tuple[Texte, float]] | None:
    """Fonction (invite, système) → (Texte, coût) selon le moteur IA ; None si Claude n'est pas disponible."""
    modele = settings.modele_preparation
    if settings.moteur_ia == "abonnement":
        def via_abonnement(invite: str, systeme: str):
            from candidatures import claude_code
            return claude_code.appeler(invite, systeme, Texte, modele, delai=300)
        return via_abonnement
    if settings.moteur_ia == "api" and settings.anthropic_api_key:
        def via_api(invite: str, systeme: str):
            import anthropic

            from candidatures.notation import cout_usd
            client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
            r = client.messages.parse(model=modele, max_tokens=8000, system=systeme,
                                      messages=[{"role": "user", "content": invite}], output_format=Texte)
            if r.parsed_output is None:
                raise PreparationImpossible(f"Réponse inexploitable (arrêt : {r.stop_reason})")
            return r.parsed_output, cout_usd(r.usage, modele)
        return via_api
    return None
