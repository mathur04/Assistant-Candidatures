"""Lecteurs par flux RSS : Talentsoft (Cegid) et SAP SuccessFactors."""
import re
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qs, urlparse

import logging

import httpx

from candidatures.config import Profil
from candidatures.modeles import Offre
from candidatures.sources import dedoublonner_par_id
from candidatures.sources.ats import html_vers_texte

log = logging.getLogger(__name__)


def _date(texte: str | None):
    if not texte:
        return None
    try:
        return parsedate_to_datetime(texte.replace(" Z", " +0000"))
    except (TypeError, ValueError):
        return None


def _items(contenu: bytes) -> list[ET.Element]:
    return ET.fromstring(contenu).findall(".//item")


def _txt(item: ET.Element, balise: str) -> str:
    return (item.findtext(balise) or "").strip()


# Le flux RSS Talentsoft ne renvoie que les 20 dernières offres. Pour les grands sites, on lit en plus
# des flux filtrés (par filiale, contrat, spécialité), chacun donnant ses 20 dernières offres.
# Valeur : (paramètres du flux, filiale à afficher ou None).
FLUX_TALENTSOFT: dict[str, list[tuple[str, str | None]]] = {
    "edfrecrute.edf.fr": [
        ("Rss_SalaryRange=35961", "EDF power solutions"), ("Rss_SalaryRange=33360", "Enedis"),
        ("Rss_SalaryRange=35962", "Dalkia"), ("Rss_SalaryRange=36140", "Framatome"),
        ("Rss_SalaryRange=35994", "Groupe EDF (autres filiales)"), ("Rss_SalaryRange=33361", "EDF"),
        ("Rss_Contract=34952", None), ("Rss_Contract=34950", None), ("Rss_Contract=34951", None),
        ("Rss_Specialisation=35007", None),  # ENR
        ("Rss_Specialisation=35005", None),  # Électricité
        ("Rss_Specialisation=35006", None),  # Électrotechnique
        ("Rss_Specialisation=35003", None),  # Éco-efficacité énergétique
        ("Rss_Specialisation=35034", None),  # Thermique, efficacité énergétique
        ("Rss_Specialisation=35023", None),  # Nucléaire
        ("Rss_Specialisation=35016", None),  # Ingénierie d'études
        ("Rss_Specialisation=35019", None),  # Management de projet
        ("Rss_Specialisation=34996", None),  # Automatisme / contrôle commande
        ("Rss_Specialisation=35025", None),  # Optimisation et trading d'énergie
    ],
}


class SourceTalentsoft:
    def __init__(self, nom: str, url_base: str, http: httpx.Client):
        self.entreprise = nom
        self.nom = f"ent:{nom}"
        self.url_base = url_base.rstrip("/")
        self.http = http

    def _flux(self, filtre: str = "") -> list[ET.Element]:
        params = {"LCID": 1036, **dict(p.split("=", 1) for p in filtre.split("&") if p)}
        r = self.http.get(f"{self.url_base}/handlers/offerRss.ashx", params=params, timeout=30)
        r.raise_for_status()
        return _items(r.content)

    def recuperer(self, profil: Profil) -> list[Offre]:
        elements = [(it, None) for it in self._flux()]  # le flux général doit répondre
        for filtre, filiale in FLUX_TALENTSOFT.get(urlparse(self.url_base).hostname or "", []):
            try:
                elements += [(it, filiale) for it in self._flux(filtre)]
            except (httpx.HTTPError, ET.ParseError) as e:  # un flux secondaire en panne ne bloque pas la source
                log.warning("%s : flux %s illisible (%s)", self.nom, filtre, e)
        filiales: dict[str, str] = {}
        offres = []
        for it, filiale in elements:
            lien = _txt(it, "link")
            ids = parse_qs(urlparse(lien).query).get("idOffre")
            source_id = ids[0] if ids else lien
            if filiale:
                filiales.setdefault(source_id, filiale)
            titre = re.sub(r"^\s*(?:[A-Z]+-REC-)?\d{4}-\d+\s*-\s*", "", _txt(it, "title")).strip()
            offres.append(Offre(source=self.nom, source_id=source_id, url=lien, intitule=titre,
                                description=html_vers_texte(_txt(it, "description")), entreprise=self.entreprise,
                                date_publication=_date(_txt(it, "pubDate"))))
        offres = dedoublonner_par_id(offres)
        for o in offres:
            o.entreprise = filiales.get(o.source_id, self.entreprise)
        return offres


def decouper_titre_sf(titre: str) -> tuple[str, str | None]:
    """« Intitulé (F/H) - Ville (Ville, FR, 73600) » → (« Intitulé (F/H) », « Ville, FR, 73600 »)."""
    m = re.match(r"^(.*)\(([^()]*)\)\s*$", titre)
    if not m:
        return titre.strip(), None
    intitule, lieu = m.group(1).strip(), m.group(2).strip()
    if " - " in intitule:
        intitule = intitule.rsplit(" - ", 1)[0].strip()
    return intitule, lieu


class SourceSuccessFactors:
    def __init__(self, nom: str, url_base: str, http: httpx.Client):
        self.entreprise = nom
        self.nom = f"ent:{nom}"
        self.url_base = url_base.rstrip("/")
        self.http = http

    def recuperer(self, profil: Profil) -> list[Offre]:
        termes = [t for p in profil.postes for t in (p.intitule, *p.synonymes)]
        offres = []
        for terme in termes:
            r = self.http.get(f"{self.url_base}/services/rss/job/", params={"locale": "fr_FR", "keywords": terme},
                              timeout=30)
            r.raise_for_status()
            for it in _items(r.content):
                lien = _txt(it, "link")
                m = re.search(r"/(\d{6,})/", lien)
                intitule, lieu = decouper_titre_sf(_txt(it, "title"))
                offres.append(Offre(source=self.nom, source_id=m.group(1) if m else lien, url=lien, intitule=intitule,
                                    description=html_vers_texte(_txt(it, "description")), entreprise=self.entreprise,
                                    lieu=lieu, date_publication=_date(_txt(it, "pubDate"))))
        return dedoublonner_par_id(offres)
