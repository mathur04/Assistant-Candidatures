"""Registre des entreprises surveillées : grands groupes (liste), découvertes, ajouts manuels."""
import logging
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from urllib.parse import urlparse

import yaml

from candidatures.normalisation import normaliser

log = logging.getLogger(__name__)

# Domaines d'hébergeurs partagés par plusieurs entreprises : jamais utilisés pour repérer un doublon.
HEBERGEURS = ("talent-soft.com", "greenhouse.io", "lever.co", "ashbyhq.com", "workable.com",
              "smartrecruiters.com", "myworkdayjobs.com", "teamtailor.com", "recruitee.com", "breezy.hr",
              "flatchr.io", "jobaffinity.fr", "softy.pro", "welcometothejungle.com", "jobteaser.com", "indeed.com",
              "linkedin.com", "hellowork.com", "wixsite.com", "github.io", "notion.site")


class Categorie(StrEnum):
    GRAND_GROUPE = "grand_groupe"
    PME = "pme"


class StatutEntreprise(StrEnum):
    PROPOSEE = "proposee"
    SUIVIE = "suivie"
    REFUSEE = "refusee"
    EN_PAUSE = "en_pause"


def domaine(url: str | None) -> str:
    if not url:
        return ""
    u = urlparse(url if "://" in url else "https://" + url)
    h = (u.hostname or "").lower()
    return h[4:] if h.startswith("www.") else h


def _domaine_significatif(url: str | None) -> str:
    """Domaine enregistrable (deux derniers éléments : careers.sunr.fr → sunr.fr), vide pour un hébergeur ATS."""
    d = domaine(url)
    if not d or any(d == h or d.endswith("." + h) for h in HEBERGEURS):
        return ""
    return ".".join(d.split(".")[-2:])


FORMES_JURIDIQUES = {"sa", "sas", "sasu", "sarl", "eurl", "se", "sca", "snc", "gmbh", "ag", "inc", "ltd", "llc",
                     "plc", "bv", "nv", "spa", "srl", "groupe", "group"}


def _nom_normalise(nom: str) -> str:
    mots = normaliser(nom).split()
    utiles = [m for m in mots if m not in FORMES_JURIDIQUES]
    return "".join(utiles or mots)


def _detecter(url: str | None) -> str | None:
    try:
        from candidatures.sources.ats import detecter_outil
    except ImportError:
        return None
    return detecter_outil(url)


def ajouter_entreprise(conn, nom: str, url_carrieres: str | None, categorie: Categorie, statut: StatutEntreprise,
                       origine: str, site: str | None = None, raison: str | None = None, ville: str | None = None,
                       taille: str | None = None, outil: str | None = None) -> int | None:
    nom_n = _nom_normalise(nom)
    if not nom_n or conn.execute("SELECT 1 FROM entreprises WHERE nom_normalise=?", (nom_n,)).fetchone():
        return None
    domaines = {d for d in (_domaine_significatif(site), _domaine_significatif(url_carrieres)) if d}
    for d in domaines:
        # « LIKE %.d » couvre les lignes enregistrées avant que le domaine soit réduit (jobs.engie.com).
        if conn.execute("SELECT 1 FROM entreprises WHERE domaine=? OR domaine LIKE ?", (d, "%." + d)).fetchone():
            return None
    d = _domaine_significatif(site) or _domaine_significatif(url_carrieres) or None
    cur = conn.execute(
        "INSERT INTO entreprises (nom, nom_normalise, site, domaine, url_carrieres, categorie, outil, statut, origine, "
        "raison_decouverte, ville, taille, cree_le) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (nom, nom_n, site, d, url_carrieres, str(categorie), outil or _detecter(url_carrieres), str(statut), origine,
         raison, ville, taille, datetime.now().isoformat(timespec="seconds")))
    conn.commit()
    return cur.lastrowid


def synchroniser_grands_groupes(conn, chemin_yaml: Path) -> None:
    if not chemin_yaml.exists():
        log.warning("Liste des grands groupes introuvable : %s", chemin_yaml)
        return
    for e in yaml.safe_load(chemin_yaml.read_text(encoding="utf-8")) or []:
        ajouter_entreprise(conn, e["nom"], e.get("url"), Categorie.GRAND_GROUPE, StatutEntreprise.SUIVIE, "liste",
                           outil=e.get("outil"))


def importer_profil(conn, profil) -> None:
    for e in profil.entreprises_suivies:
        ajouter_entreprise(conn, e.nom, e.url, Categorie.PME, StatutEntreprise.SUIVIE, "manuelle")


def changer_statut_entreprise(conn, id: int, statut: StatutEntreprise) -> None:
    conn.execute("UPDATE entreprises SET statut=? WHERE id=?", (str(statut), id))
    conn.commit()


def definir_url_carrieres(conn, id: int, url: str) -> None:
    conn.execute("UPDATE entreprises SET url_carrieres=?, outil=?, empreinte_page=NULL WHERE id=?",
                 (url, _detecter(url), id))
    conn.commit()


def obtenir_entreprise(conn, id: int):
    return conn.execute("SELECT * FROM entreprises WHERE id=?", (id,)).fetchone()


def lister_entreprises(conn, statut: StatutEntreprise | None = None) -> list:
    if statut is None:
        return conn.execute("SELECT * FROM entreprises ORDER BY categorie, nom").fetchall()
    return conn.execute("SELECT * FROM entreprises WHERE statut=? ORDER BY categorie, nom", (str(statut),)).fetchall()


def noms_connus(conn) -> list[str]:
    return [r[0] for r in conn.execute("SELECT nom FROM entreprises ORDER BY nom")]


def enregistrer_resultat_scan(conn, id: int, resultat: str, empreinte: str | None = None) -> None:
    maintenant = datetime.now().isoformat(timespec="seconds")
    if empreinte is None:
        conn.execute("UPDATE entreprises SET dernier_scan=?, dernier_resultat=? WHERE id=?", (maintenant, resultat, id))
    else:
        conn.execute("UPDATE entreprises SET dernier_scan=?, dernier_resultat=?, empreinte_page=? WHERE id=?",
                     (maintenant, resultat, empreinte, id))
    conn.commit()
