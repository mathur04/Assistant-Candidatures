"""Lecteur générique : la page carrières est lue par Claude, seulement si elle a changé."""
import logging
from datetime import date
from typing import Callable

import anthropic
import pydantic
from pydantic import BaseModel

from candidatures.config import Profil
from candidatures.db import incrementer_compteur, lire_compteur
from candidatures.modeles import Offre
from candidatures.notation import cout_usd
from candidatures.pages import Page, empreinte_page
from candidatures.registre import enregistrer_resultat_scan
from candidatures.sources.ats import contrat_depuis

log = logging.getLogger(__name__)

MAX_TEXTE = 30_000
MAX_DESCRIPTION = 15_000
MAX_PAGES = 3

CONSIGNES = """Tu reçois le texte visible et la liste numérotée des liens d'une page carrières d'entreprise.
Extrais les offres d'emploi présentes sur cette page.

Règles :
- `url` doit être recopiée exactement depuis la liste des liens (jamais inventée ni modifiée).
- Ignore les liens qui ne sont pas des offres (candidature spontanée, mentions légales, réseaux sociaux, actualités).
- `lieu` et `contrat` : seulement s'ils sont visibles, sinon null.
- `contient_offres` : false si la page ne présente aucune liste d'offres (mauvaise page).
- `page_suivante` : l'URL du lien vers la page suivante de la liste d'offres s'il existe, sinon null."""


class OffreExtraite(BaseModel):
    intitule: str
    url: str
    lieu: str | None
    contrat: str | None


class ExtractionPage(BaseModel):
    contient_offres: bool
    offres: list[OffreExtraite]
    page_suivante: str | None


class ExtractionImpossible(Exception):
    pass


class PlafondAtteint(Exception):
    pass


def _contenu(page: Page) -> str:
    liens = "\n".join(f"{i}. {t} → {u}" for i, (t, u) in enumerate(page.liens, 1))
    return f"URL de la page : {page.url}\n\n## Texte visible\n{page.texte[:MAX_TEXTE]}\n\n## Liens\n{liens}"


def extraire_claude_code(modele: str, page: Page, appeler=None) -> tuple[ExtractionPage, float]:
    """Variante abonnement : QuotaAtteint est propagé pour arrêter les lectures du scan."""
    from candidatures.claude_code import ClaudeCodeIndisponible, QuotaAtteint
    if appeler is None:
        from candidatures.claude_code import appeler
    try:
        return appeler(_contenu(page), CONSIGNES, ExtractionPage, modele)
    except QuotaAtteint:
        raise
    except ClaudeCodeIndisponible as e:
        raise ExtractionImpossible(str(e)) from e


def extraire(client, modele: str, page: Page) -> tuple[ExtractionPage, float]:
    contenu = _contenu(page)
    try:
        r = client.messages.parse(model=modele, max_tokens=16000, system=CONSIGNES,
                                  messages=[{"role": "user", "content": contenu}], output_format=ExtractionPage)
    except anthropic.APIError as e:
        raise ExtractionImpossible(f"Erreur de l'API Claude : {e}") from e
    except pydantic.ValidationError as e:
        raise ExtractionImpossible(f"Réponse invalide : {e.error_count()} erreur(s)") from e
    if r.stop_reason == "refusal" or r.parsed_output is None:
        raise ExtractionImpossible(f"Extraction inexploitable (arrêt : {r.stop_reason})")
    return r.parsed_output, cout_usd(r.usage, modele)


class SourceGenerique:
    filtre_intitule = False

    def __init__(self, entreprise, conn, telecharger, extracteur: Callable[[Page], tuple[ExtractionPage, float]],
                 plafond_extractions: int):
        self.entreprise = entreprise
        self.conn = conn
        self.telecharger = telecharger
        self.extracteur = extracteur
        self.plafond = plafond_extractions
        self.nom = f"ent:{entreprise['nom']}"
        self.cout_usd = 0.0

    def _extraire(self, page: Page) -> ExtractionPage:
        if lire_compteur(self.conn, "extractions", date.today()) >= self.plafond:
            raise PlafondAtteint("Plafond quotidien d'extraction atteint")
        # Compté avant l'appel : un appel échoué est payé aussi, le plafond borne les appels faits.
        incrementer_compteur(self.conn, "extractions", date.today())
        extraction, cout = self.extracteur(page)
        self.cout_usd += cout
        return extraction

    def _connue(self, url: str) -> bool:
        return self.conn.execute("SELECT 1 FROM offres WHERE source=? AND source_id=?", (self.nom, url)).fetchone() is not None

    def recuperer(self, profil: Profil) -> list[Offre]:
        id_ = self.entreprise["id"]
        page = self.telecharger.page(self.entreprise["url_carrieres"])
        empreinte = empreinte_page(page)
        if empreinte == self.entreprise["empreinte_page"]:
            enregistrer_resultat_scan(self.conn, id_, "Inchangée")
            return []
        trouvees: dict[str, OffreExtraite] = {}
        for numero in range(MAX_PAGES):
            extraction = self._extraire(page)
            if numero == 0 and not extraction.contient_offres:
                enregistrer_resultat_scan(self.conn, id_, "Aucune offre trouvée sur cette page (URL à vérifier)", empreinte)
                return []
            reelles = {u for _, u in page.liens}
            for o in extraction.offres:
                if o.url in reelles:
                    trouvees.setdefault(o.url, o)
                else:
                    log.warning("%s : URL d'offre absente de la page, ignorée : %s", self.nom, o.url)
            suivante = extraction.page_suivante
            if not suivante or suivante not in reelles or numero == MAX_PAGES - 1:
                break
            page = self.telecharger.page(suivante)
        offres = []
        for url, o in trouvees.items():
            if self._connue(url):
                continue
            try:
                description = self.telecharger.page(url).texte[:MAX_DESCRIPTION]
            except Exception as e:  # la description manque, l'offre reste utile
                log.warning("%s : page d'offre illisible %s : %s", self.nom, url, e)
                description = ""
            offres.append(Offre(source=self.nom, source_id=url, url=url, intitule=o.intitule, description=description,
                                entreprise=self.entreprise["nom"], lieu=o.lieu, contrat=contrat_depuis(o.contrat)))
        enregistrer_resultat_scan(self.conn, id_, f"{len(trouvees)} offre(s)", empreinte)
        return offres
