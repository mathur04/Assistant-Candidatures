"""Sources : pages carrières hébergées sur un outil de recrutement (ATS) à liste publique."""
import html
import re
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx

from candidatures.config import EntrepriseSuivie, Profil
from candidatures.filtres import intitule_correspond
from candidatures.modeles import Contrat, Offre, Teletravail


def detecter_ats(url: str) -> tuple[str, str] | None:
    u = urlparse(url if "://" in url else "https://" + url)
    hote = (u.hostname or "").lower()
    segments = [s for s in u.path.split("/") if s]
    premier = segments[0] if segments else None
    if hote in ("boards.greenhouse.io", "job-boards.greenhouse.io") and premier:
        return ("greenhouse", premier)
    if hote == "jobs.lever.co" and premier:
        return ("lever", premier)
    if hote == "jobs.eu.lever.co" and premier:
        return ("lever-eu", premier)
    if hote == "jobs.ashbyhq.com" and premier:
        return ("ashby", premier)
    if hote == "apply.workable.com" and premier:
        return ("workable", premier)
    if hote.endswith(".workable.com") and hote.count(".") == 2 and hote.split(".")[0] not in ("www", "apply"):
        return ("workable", hote.split(".")[0])
    if hote in ("jobs.smartrecruiters.com", "careers.smartrecruiters.com") and premier:
        return ("smartrecruiters", premier)
    return None


INTERDITS = ("indeed.", "linkedin.com", "welcometothejungle.com", "hellowork.com", "apec.fr")


def detecter_outil(url: str | None) -> str:
    if not url:
        return "non_pris_en_charge"
    hote = (urlparse(url if "://" in url else "https://" + url).hostname or "").lower()
    if any(i in hote for i in INTERDITS):
        return "non_pris_en_charge"
    if hote.endswith(".talent-soft.com"):
        return "talentsoft"
    det = detecter_ats(url)
    return det[0] if det else "generique"


def html_vers_texte(contenu: str | None) -> str:
    if not contenu:
        return ""
    t = html.unescape(contenu)
    t = re.sub(r"<\s*(br|/p|/li|/h\d)\s*/?>", "\n", t, flags=re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    t = html.unescape(t)
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n\n", t)).strip()


def contrat_depuis(texte: str | None) -> Contrat:
    t = (texte or "").lower()
    for motif, c in [(r"apprentice(ship)?|alternance|apprenti(e|ssage)?", Contrat.ALTERNANCE),
                     (r"intern(ship)?|stage|stagiaire", Contrat.STAGE),
                     (r"freelance", Contrat.FREELANCE),
                     (r"contract|contractor|cdd|temporary", Contrat.CDD),
                     (r"full[- ]?time|permanent|cdi", Contrat.CDI)]:
        if re.search(rf"(?<![\w-])(?:{motif})(?![\w-])", t):
            return c
    return Contrat.INCONNU


def _date(v) -> datetime | None:
    if v is None:
        return None
    try:
        if isinstance(v, (int, float)):
            return datetime.fromtimestamp(v / 1000, tz=timezone.utc)
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except (ValueError, OSError):
        return None


class SourceATS:
    def __init__(self, entreprise: EntrepriseSuivie, http: httpx.Client, nom_source: str | None = None):
        det = detecter_ats(entreprise.url)
        if det is None:
            raise ValueError(f"Page carrières non prise en charge : {entreprise.nom} ({entreprise.url})")
        self.type, self.ident = det
        self.entreprise = entreprise
        self.http = http
        self.nom = nom_source or f"ats:{entreprise.nom}"

    def _get(self, url: str, **params):
        r = self.http.get(url, params=params or None, timeout=30)
        r.raise_for_status()
        return r.json()

    def _offre(self, **kw) -> Offre:
        return Offre(source=self.nom, entreprise=self.entreprise.nom, **kw)

    def recuperer(self, profil: Profil) -> list[Offre]:
        return getattr(self, "_" + self.type.replace("-", "_"))(profil)

    def _greenhouse(self, profil):
        d = self._get(f"https://boards-api.greenhouse.io/v1/boards/{self.ident}/jobs", content="true")
        res = []
        for j in d.get("jobs", []):
            desc = html_vers_texte(j.get("content"))
            res.append(self._offre(source_id=str(j["id"]), url=j.get("absolute_url") or "", intitule=j.get("title") or "",
                                   description=desc, lieu=(j.get("location") or {}).get("name"),
                                   date_publication=_date(j.get("updated_at"))))  # pas de champ contrat structuré
        return res

    def _lever_commun(self, base):
        d = self._get(f"{base}/v0/postings/{self.ident}", mode="json")
        tele = {"remote": Teletravail.TOTAL, "hybrid": Teletravail.PARTIEL, "onsite": Teletravail.AUCUN}
        res = []
        for j in d:
            cat = j.get("categories") or {}
            listes = "\n".join(f"{l.get('text', '')}\n{html_vers_texte(l.get('content'))}" for l in j.get("lists", []))
            res.append(self._offre(source_id=str(j["id"]), url=j.get("hostedUrl") or "", intitule=j.get("text") or "",
                                   description=((j.get("descriptionPlain") or "") + "\n" + listes).strip(),
                                   lieu=cat.get("location"), contrat=contrat_depuis(cat.get("commitment")),
                                   teletravail=tele.get(j.get("workplaceType") or "", Teletravail.INCONNU),
                                   date_publication=_date(j.get("createdAt"))))
        return res

    def _lever(self, profil):
        return self._lever_commun("https://api.lever.co")

    def _lever_eu(self, profil):
        return self._lever_commun("https://api.eu.lever.co")

    def _ashby(self, profil):
        d = self._get(f"https://api.ashbyhq.com/posting-api/job-board/{self.ident}")
        return [self._offre(source_id=str(j["id"]), url=j.get("jobUrl") or "", intitule=j.get("title") or "",
                            description=j.get("descriptionPlain") or "", lieu=j.get("location"),
                            contrat=contrat_depuis(j.get("employmentType")),
                            teletravail=Teletravail.TOTAL if j.get("isRemote") else Teletravail.INCONNU,
                            date_publication=_date(j.get("publishedAt"))) for j in d.get("jobs", [])]

    def _workable(self, profil):
        d = self._get(f"https://apply.workable.com/api/v1/widget/accounts/{self.ident}", details="true")
        res = []
        for j in d.get("jobs", []):
            lieu = ", ".join(x for x in (j.get("city"), j.get("country")) if x) or None
            res.append(self._offre(source_id=str(j["shortcode"]), url=j.get("url") or "", intitule=j.get("title") or "",
                                   description=html_vers_texte(j.get("description")), lieu=lieu,
                                   contrat=contrat_depuis(j.get("employment_type")),
                                   teletravail=Teletravail.TOTAL if j.get("telecommuting") else Teletravail.INCONNU,
                                   date_publication=_date(j.get("published_on"))))
        return res

    def _smartrecruiters(self, profil):
        base = f"https://api.smartrecruiters.com/v1/companies/{self.ident}/postings"
        d = self._get(base, limit=100)
        res = []
        for j in d.get("content", []):
            desc = ""
            if intitule_correspond(j.get("name") or "", profil):
                det = self._get(f"{base}/{j['id']}")
                sections = ((det.get("jobAd") or {}).get("sections") or {}).values()
                desc = "\n\n".join(html_vers_texte(s.get("text")) for s in sections if isinstance(s, dict))
            loc = j.get("location") or {}
            res.append(self._offre(source_id=str(j["id"]), url=f"https://jobs.smartrecruiters.com/{self.ident}/{j['id']}",
                                   intitule=j.get("name") or "", description=desc, lieu=loc.get("city"),
                                   contrat=contrat_depuis((j.get("typeOfEmployment") or {}).get("label")),
                                   teletravail=Teletravail.TOTAL if loc.get("remote") else Teletravail.INCONNU,
                                   date_publication=_date(j.get("releasedDate"))))
        return res
