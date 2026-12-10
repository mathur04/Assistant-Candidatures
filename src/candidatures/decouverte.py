"""Découverte hebdomadaire d'entreprises : recherche web par Claude, puis structuration."""
import logging

import anthropic
import pydantic
from pydantic import BaseModel

from candidatures.config import Profil, Settings
from candidatures.notation import cout_usd
from candidatures.registre import Categorie, StatutEntreprise, ajouter_entreprise, noms_connus

log = logging.getLogger(__name__)

MAX_RECHERCHES = 20
MAX_ENTREPRISES = 30
MAX_REPRISES = 5
PRIX_RECHERCHE = 0.01  # 10 $ pour 1000 recherches web
MODELE_STRUCTURATION = "claude-haiku-5-5"


class EntrepriseTrouvee(BaseModel):
    nom: str
    site: str | None
    url_carrieres: str | None
    ville: str | None
    taille: str | None
    raison: str


class ResultatDecouverte(BaseModel):
    entreprises: list[EntrepriseTrouvee]


class DecouverteImpossible(Exception):
    pass


def _consigne(profil: Profil, exclus: list[str]) -> str:
    postes = ", ".join(t for p in profil.postes for t in (p.intitule, *p.synonymes))
    return f"""Trouve des entreprises françaises (startups, PME, ETI) susceptibles de recruter le candidat ci-dessous.

Secteurs : photovoltaïque, autoconsommation, énergies renouvelables, stockage d'énergie, bureaux d'études électriques.
Zone : toute la France.
Postes visés : {postes}.
Ce que cherche le candidat : {profil.recherche or "non précisé"}

Pour chaque entreprise, trouve si possible l'adresse exacte de sa page carrières (là où sont listées ses offres).

N'inclus PAS :
- les cabinets de recrutement, agences d'intérim, sites d'offres d'emploi et agrégateurs ;
- les grands groupes et les entreprises déjà connues suivantes : {", ".join(exclus) or "aucune"}.

Donne au plus {MAX_ENTREPRISES} entreprises. Pour chacune : nom, site web, URL de la page carrières (si trouvée), \
ville, taille estimée, et une phrase expliquant pourquoi elle est pertinente pour ce candidat."""


def _texte(reponse) -> str:
    return "\n".join(b.text for b in reponse.content if getattr(b, "type", "") == "text").strip()


def _cout(usage, modele: str) -> float:
    recherches = getattr(getattr(usage, "server_tool_use", None), "web_search_requests", 0) or 0
    return cout_usd(usage, modele) + recherches * PRIX_RECHERCHE


def rechercher(client, modele: str, profil: Profil, exclus: list[str]) -> tuple[str, float]:
    messages = [{"role": "user", "content": _consigne(profil, exclus)}]
    outils = [{"type": "web_search_20260209", "name": "web_search", "max_uses": MAX_RECHERCHES,
               "user_location": {"type": "approximate", "country": "FR"}}]
    cout = 0.0
    try:
        for _ in range(MAX_REPRISES + 1):
            r = client.beta.messages.create(model=modele, max_tokens=16000, betas=["server-side-fallback-2026-07-01"],
                                            fallbacks="default", tools=outils, messages=messages)
            cout += _cout(r.usage, modele)
            if r.stop_reason != "pause_turn":
                break
            messages = [messages[0], {"role": "assistant", "content": r.content}]
    except anthropic.APIError as e:
        raise DecouverteImpossible(f"Erreur de l'API Claude : {e}") from e
    if r.stop_reason == "refusal":
        raise DecouverteImpossible("Claude a refusé la recherche")
    return _texte(r), cout


def structurer(client, texte: str) -> tuple[ResultatDecouverte, float]:
    try:
        r = client.messages.parse(
            model=MODELE_STRUCTURATION, max_tokens=8000,
            system="Recopie fidèlement les entreprises décrites dans le texte, sans en ajouter ni inventer d'URL.",
            messages=[{"role": "user", "content": texte}], output_format=ResultatDecouverte)
    except (anthropic.APIError, pydantic.ValidationError) as e:
        raise DecouverteImpossible(f"Structuration impossible : {e}") from e
    if r.parsed_output is None:
        raise DecouverteImpossible(f"Structuration inexploitable (arrêt : {r.stop_reason})")
    return r.parsed_output, cout_usd(r.usage, MODELE_STRUCTURATION)


def rechercher_claude_code(modele: str, profil: Profil, exclus: list[str], appeler=None) -> tuple[ResultatDecouverte, float]:
    from candidatures.claude_code import ClaudeCodeIndisponible
    if appeler is None:
        from candidatures.claude_code import appeler
    systeme = ("Tu fais des recherches web pour un candidat. N'invente aucune entreprise ni aucune URL : "
               "ne donne une URL que si tu l'as vue dans tes résultats de recherche.")
    try:
        return appeler(_consigne(profil, exclus), systeme, ResultatDecouverte, modele, outils=("WebSearch",), delai=900)
    except ClaudeCodeIndisponible as e:
        raise DecouverteImpossible(str(e)) from e


def decouvrir(conn, client, settings: Settings, profil: Profil, appeler=None) -> list[int]:
    if settings.moteur_ia == "abonnement":
        resultat, cout1 = rechercher_claude_code(settings.modele_decouverte, profil, noms_connus(conn), appeler)
        cout2 = 0.0
    else:
        texte, cout1 = rechercher(client, settings.modele_decouverte, profil, noms_connus(conn))
        resultat, cout2 = structurer(client, texte)
    ids = []
    for e in resultat.entreprises[:MAX_ENTREPRISES]:
        i = ajouter_entreprise(conn, e.nom, e.url_carrieres, Categorie.PME, StatutEntreprise.PROPOSEE, "decouverte",
                               site=e.site, raison=e.raison, ville=e.ville, taille=e.taille)
        if i is not None:
            ids.append(i)
    log.info("Découverte : %d entreprise(s) proposée(s), coût %.4f $", len(ids), cout1 + cout2)
    return ids
