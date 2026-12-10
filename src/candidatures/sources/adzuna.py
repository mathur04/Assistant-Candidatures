"""Source : API officielle Adzuna (France)."""
from datetime import datetime

import httpx

from candidatures.config import Profil
from candidatures.modeles import Contrat, Offre
from candidatures.sources import dedoublonner_par_id, requete_poste

URL_BASE = "https://api.adzuna.com/v1/api/jobs/fr/search"
PAR_PAGE = 50
PAGES_MAX = 3
_CONTRATS = {"permanent": Contrat.CDI, "contract": Contrat.CDD}


class SourceAdzuna:
    nom = "adzuna"

    def __init__(self, app_id: str, app_key: str, http: httpx.Client):
        self.app_id = app_id
        self.app_key = app_key
        self.http = http

    def recuperer(self, profil: Profil) -> list[Offre]:
        offres: list[Offre] = []
        for poste in profil.postes:
            for page in range(1, PAGES_MAX + 1):
                r = self.http.get(f"{URL_BASE}/{page}", params={
                    "app_id": self.app_id, "app_key": self.app_key,
                    "what": requete_poste(poste.intitule, profil), "where": profil.lieu.ville,
                    "distance": profil.lieu.rayon_km, "max_days_old": 3,
                    "results_per_page": PAR_PAGE, "content-type": "application/json"}, timeout=30)
                r.raise_for_status()
                resultats = r.json().get("results", [])
                offres += [self._convertir(o) for o in resultats]
                if len(resultats) < PAR_PAGE:
                    break
        return dedoublonner_par_id(offres)

    def _convertir(self, o: dict) -> Offre:
        predit = str(o.get("salary_is_predicted", "0")) == "1"
        smin = None if predit or o.get("salary_min") is None else round(o["salary_min"])
        smax = None if predit or o.get("salary_max") is None else round(o["salary_max"])
        date = None
        if o.get("created"):
            try:
                date = datetime.fromisoformat(o["created"].replace("Z", "+00:00"))
            except ValueError:
                pass
        return Offre(
            source=self.nom, source_id=str(o["id"]), url=o.get("redirect_url") or "", intitule=o.get("title") or "",
            description=o.get("description") or "", entreprise=(o.get("company") or {}).get("display_name") or None,
            lieu=(o.get("location") or {}).get("display_name"), lat=o.get("latitude"), lon=o.get("longitude"),
            contrat=_CONTRATS.get(o.get("contract_type") or "", Contrat.INCONNU),
            salaire_min=smin, salaire_max=smax, date_publication=date)
