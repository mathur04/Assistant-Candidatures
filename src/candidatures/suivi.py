"""Suivi des candidatures : étape, date de candidature, rappel, contact, notes et journal."""
import uuid
from datetime import date, datetime, timedelta
from enum import StrEnum

DELAI_RELANCE = timedelta(days=7)


class Etape(StrEnum):
    ENVOYEE = "envoyee"
    RELANCEE = "relancee"
    ENTRETIEN = "entretien"
    OFFRE = "offre"
    REFUS = "refus"
    ABANDON = "abandon"


LIBELLES_ETAPE = {Etape.ENVOYEE: "Candidature envoyée", Etape.RELANCEE: "Relancée", Etape.ENTRETIEN: "Entretien",
                  Etape.OFFRE: "Offre reçue", Etape.REFUS: "Refusée", Etape.ABANDON: "Abandonnée"}
FINALES = {Etape.OFFRE, Etape.REFUS, Etape.ABANDON}


def _journal(conn, id: int, texte: str) -> None:
    conn.execute("INSERT INTO evenements (offre_id, date, texte) VALUES (?, ?, ?)",
                 (id, datetime.now().isoformat(timespec="seconds"), texte))


def ouvrir_suivi(conn, id: int, aujourd_hui: date) -> None:
    """Passe l'offre en « Postulé » et démarre le suivi, sauf s'il est déjà ouvert."""
    o = conn.execute("SELECT etape FROM offres WHERE id=?", (id,)).fetchone()
    if o is None:
        return
    if o["etape"] is None:
        conn.execute("UPDATE offres SET statut='postule', etape=?, postule_le=?, rappel_le=? WHERE id=?",
                     (Etape.ENVOYEE.value, aujourd_hui.isoformat(), (aujourd_hui + DELAI_RELANCE).isoformat(), id))
        _journal(conn, id, LIBELLES_ETAPE[Etape.ENVOYEE])
    else:
        conn.execute("UPDATE offres SET statut='postule' WHERE id=?", (id,))
    conn.commit()


def changer_etape(conn, id: int, etape: Etape, aujourd_hui: date) -> None:
    ouvrir_suivi(conn, id, aujourd_hui)
    if conn.execute("SELECT etape FROM offres WHERE id=?", (id,)).fetchone()["etape"] == etape.value:
        return
    if etape in FINALES:
        rappel = None
    elif etape in (Etape.ENVOYEE, Etape.RELANCEE):
        rappel = (aujourd_hui + DELAI_RELANCE).isoformat()
    else:  # entretien : on garde le rappel choisi par l'utilisateur
        rappel = conn.execute("SELECT rappel_le FROM offres WHERE id=?", (id,)).fetchone()["rappel_le"]
    conn.execute("UPDATE offres SET etape=?, rappel_le=? WHERE id=?", (etape.value, rappel, id))
    _journal(conn, id, LIBELLES_ETAPE[etape])
    conn.commit()


def mettre_a_jour_suivi(conn, id: int, rappel_le: date | None, contact: str | None, notes: str | None) -> None:
    conn.execute("UPDATE offres SET rappel_le=?, contact=?, notes=? WHERE id=?",
                 (rappel_le.isoformat() if rappel_le else None, (contact or "").strip() or None,
                  (notes or "").strip() or None, id))
    conn.commit()


def evenements(conn, id: int) -> list:
    return conn.execute("SELECT * FROM evenements WHERE offre_id=? ORDER BY date, id", (id,)).fetchall()


def lister_candidatures(conn, aujourd_hui: date) -> dict[str, list]:
    rows = conn.execute("SELECT * FROM offres WHERE statut='postule' AND doublon_de IS NULL "
                        "ORDER BY rappel_le IS NULL, rappel_le, postule_le DESC, id DESC").fetchall()
    finales = {e.value for e in FINALES}
    jour = aujourd_hui.isoformat()
    r: dict[str, list] = {"a_faire": [], "en_cours": [], "terminees": []}
    for o in rows:
        if o["etape"] in finales:
            r["terminees"].append(o)
        elif o["rappel_le"] and o["rappel_le"] <= jour:
            r["a_faire"].append(o)
        else:
            r["en_cours"].append(o)
    return r


def nb_rappels(conn, aujourd_hui: date) -> int:
    return len(lister_candidatures(conn, aujourd_hui)["a_faire"])


def ajouter_candidature_manuelle(conn, entreprise: str, intitule: str, url: str, lieu: str | None, contrat: str,
                                 aujourd_hui: date) -> int:
    """Candidature faite hors de l'app : elle rejoint les offres retenues, déjà en suivi."""
    cur = conn.execute(
        "INSERT INTO offres (source, source_id, url, intitule, description, entreprise, lieu, contrat, teletravail, "
        "date_detection, etat_filtre, raisons_rejet) VALUES ('manuelle', ?, ?, ?, '', ?, ?, ?, 'INCONNU', ?, 'retenue', '[]')",
        (uuid.uuid4().hex, url.strip(), intitule.strip(), entreprise.strip() or None, (lieu or "").strip() or None,
         contrat, datetime.now().isoformat(timespec="seconds")))
    conn.commit()
    ouvrir_suivi(conn, cur.lastrowid, aujourd_hui)
    return cur.lastrowid
