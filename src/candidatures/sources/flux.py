"""Lecteurs par flux RSS : Talentsoft (Cegid) et SAP SuccessFactors."""
import re
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qs, urlparse

import httpx

from candidatures.config import Profil
from candidatures.modeles import Offre
from candidatures.sources import dedoublonner_par_id
from candidatures.sources.ats import html_vers_texte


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


class SourceTalentsoft:
    def __init__(self, nom: str, url_base: str, http: httpx.Client):
        self.entreprise = nom
        self.nom = f"ent:{nom}"
        self.url_base = url_base.rstrip("/")
        self.http = http

    def recuperer(self, profil: Profil) -> list[Offre]:
        r = self.http.get(f"{self.url_base}/handlers/offerRss.ashx", params={"LCID": 1036}, timeout=30)
        r.raise_for_status()
        offres = []
        for it in _items(r.content):
            lien = _txt(it, "link")
            ids = parse_qs(urlparse(lien).query).get("idOffre")
            titre = re.sub(r"^\s*\d{4}-\d+\s*-\s*", "", _txt(it, "title")).strip()
            offres.append(Offre(source=self.nom, source_id=ids[0] if ids else lien, url=lien, intitule=titre,
                                description=html_vers_texte(_txt(it, "description")), entreprise=self.entreprise,
                                date_publication=_date(_txt(it, "pubDate"))))
        return dedoublonner_par_id(offres)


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
