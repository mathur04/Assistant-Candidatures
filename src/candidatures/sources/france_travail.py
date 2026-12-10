"""Source : API officielle France Travail « Offres d'emploi v2 »."""
import re
from datetime import datetime

import httpx

from candidatures.config import Profil
from candidatures.modeles import Contrat, Offre
from candidatures.sources import dedoublonner_par_id, requete_poste

URL_TOKEN = "https://entreprise.francetravail.fr/connexion/oauth2/access_token"
URL_RECHERCHE = "https://api.francetravail.io/partenaire/offresdemploi/v2/offres/search"
URL_DETAIL = "https://candidat.francetravail.fr/offres/recherche/detail/{id}"
TAILLE_PAGE = 150
PAGES_MAX = 3

_CONTRATS = {"CDI": Contrat.CDI, "CDD": Contrat.CDD, "MIS": Contrat.INTERIM, "LIB": Contrat.FREELANCE}


def parse_salaire_ft(libelle: str | None) -> tuple[int | None, int | None]:
    if not libelle:
        return (None, None)
    montants = [float(m) for m in re.findall(r"(\d+(?:\.\d+)?)\s*Euros", libelle)]
    if not montants:
        return (None, None)
    bas, haut = montants[0], montants[-1]
    if libelle.startswith("Annuel"):
        facteur = 1
    elif libelle.startswith("Mensuel"):
        m = re.search(r"sur\s+(\d+(?:\.\d+)?)\s*mois", libelle)
        facteur = float(m.group(1)) if m else 12
    else:
        return (None, None)
    return (round(bas * facteur), round(haut * facteur))


def _date(texte: str | None) -> datetime | None:
    if not texte:
        return None
    try:
        return datetime.fromisoformat(texte.replace("Z", "+00:00"))
    except ValueError:
        return None


class SourceFranceTravail:
    nom = "france_travail"

    def __init__(self, client_id: str, client_secret: str, geocodeur, http: httpx.Client):
        self.client_id = client_id
        self.client_secret = client_secret
        self.geocodeur = geocodeur
        self.http = http

    def _jeton(self) -> str:
        r = self.http.post(URL_TOKEN, params={"realm": "/partenaire"}, data={
            "grant_type": "client_credentials", "client_id": self.client_id,
            "client_secret": self.client_secret, "scope": "api_offresdemploiv2 o2dsoffre"}, timeout=30)
        r.raise_for_status()
        return r.json()["access_token"]

    def recuperer(self, profil: Profil) -> list[Offre]:
        jeton = self._jeton()
        commune = self.geocodeur.commune(profil.lieu.ville, profil.lieu.code_postal)
        if commune is None:
            raise ValueError(f"Commune introuvable : {profil.lieu.ville} ({profil.lieu.code_postal})")
        offres: list[Offre] = []
        for poste in profil.postes:
            for page in range(PAGES_MAX):
                debut = page * TAILLE_PAGE
                r = self.http.get(URL_RECHERCHE, headers={"Authorization": f"Bearer {jeton}"}, params={
                    "motsCles": requete_poste(poste.intitule, profil), "commune": commune.code_insee,
                    "distance": profil.lieu.rayon_km, "publieeDepuis": 3,
                    "range": f"{debut}-{debut + TAILLE_PAGE - 1}"}, timeout=30)
                r.raise_for_status()
                if r.status_code == 204:
                    break
                resultats = r.json().get("resultats", [])
                offres += [self._convertir(o) for o in resultats]
                if r.status_code != 206 or len(resultats) < TAILLE_PAGE:
                    break
        return dedoublonner_par_id(offres)

    def _convertir(self, o: dict) -> Offre:
        lieu = o.get("lieuTravail") or {}
        contrat = Contrat.ALTERNANCE if o.get("alternance") else _CONTRATS.get(o.get("typeContrat") or "", Contrat.INCONNU)
        smin, smax = parse_salaire_ft((o.get("salaire") or {}).get("libelle"))
        url = (o.get("origineOffre") or {}).get("urlOrigine") or URL_DETAIL.format(id=o["id"])
        return Offre(
            source=self.nom, source_id=str(o["id"]), url=url, intitule=o.get("intitule") or "",
            description=o.get("description") or "", entreprise=(o.get("entreprise") or {}).get("nom") or None,
            lieu=lieu.get("libelle"), lat=lieu.get("latitude"), lon=lieu.get("longitude"),
            contrat=contrat, salaire_min=smin, salaire_max=smax, date_publication=_date(o.get("dateCreation")))
