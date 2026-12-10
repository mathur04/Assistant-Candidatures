"""Base SQLite : schéma et requêtes."""
import json
import sqlite3
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from candidatures.modeles import Notation, Offre, Statut

SCHEMA = """
CREATE TABLE IF NOT EXISTS executions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    debut TEXT NOT NULL,
    fin TEXT,
    rapport_json TEXT
);
CREATE TABLE IF NOT EXISTS offres (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    source_id TEXT NOT NULL,
    url TEXT NOT NULL,
    intitule TEXT NOT NULL,
    description TEXT NOT NULL,
    entreprise TEXT,
    lieu TEXT,
    lat REAL,
    lon REAL,
    lieu_verifie INTEGER NOT NULL DEFAULT 0,
    contrat TEXT NOT NULL,
    salaire_min INTEGER,
    salaire_max INTEGER,
    teletravail TEXT NOT NULL,
    date_publication TEXT,
    date_detection TEXT NOT NULL,
    execution_detection INTEGER REFERENCES executions(id),
    empreinte TEXT,
    doublon_de INTEGER REFERENCES offres(id),
    etat_filtre TEXT,
    raisons_rejet TEXT,
    statut TEXT NOT NULL DEFAULT 'nouvelle',
    score INTEGER,
    notation_json TEXT,
    note_le TEXT,
    cout_usd REAL,
    emailee_le TEXT,
    UNIQUE(source, source_id)
);
CREATE INDEX IF NOT EXISTS idx_offres_empreinte ON offres(empreinte);
CREATE TABLE IF NOT EXISTS entreprises (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nom TEXT NOT NULL,
    nom_normalise TEXT NOT NULL UNIQUE,
    site TEXT,
    domaine TEXT,
    url_carrieres TEXT,
    categorie TEXT NOT NULL,
    outil TEXT,
    statut TEXT NOT NULL,
    origine TEXT NOT NULL,
    raison_decouverte TEXT,
    ville TEXT,
    taille TEXT,
    cree_le TEXT NOT NULL,
    dernier_scan TEXT,
    dernier_resultat TEXT,
    empreinte_page TEXT
);
CREATE TABLE IF NOT EXISTS compteurs (
    jour TEXT NOT NULL,
    cle TEXT NOT NULL,
    valeur INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (jour, cle)
);
CREATE TABLE IF NOT EXISTS evenements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    offre_id INTEGER NOT NULL REFERENCES offres(id),
    date TEXT NOT NULL,
    texte TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS preparations (
    offre_id INTEGER NOT NULL REFERENCES offres(id),
    type TEXT NOT NULL,
    texte TEXT NOT NULL,
    cree_le TEXT NOT NULL,
    cout_usd REAL,
    PRIMARY KEY (offre_id, type)
);
CREATE TABLE IF NOT EXISTS geo_cache (
    cle TEXT PRIMARY KEY,
    lat REAL,
    lon REAL
);
"""

_CHAMPS = ["url", "intitule", "description", "entreprise", "lieu", "lat", "lon", "contrat",
           "salaire_min", "salaire_max", "teletravail", "date_publication"]


def _maintenant() -> str:
    return datetime.now().isoformat(timespec="seconds")


def connecter(chemin: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(chemin, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    _migrer(conn)
    return conn


_COLONNES_AJOUTEES = ["emailee_le", "etape", "postule_le", "rappel_le", "contact", "notes"]


def _migrer(conn) -> None:
    colonnes = {r[1] for r in conn.execute("PRAGMA table_info(offres)")}
    for c in _COLONNES_AJOUTEES:
        if c not in colonnes:
            conn.execute(f"ALTER TABLE offres ADD COLUMN {c} TEXT")
    conn.commit()


def _valeurs(offre: Offre) -> dict:
    return {
        "url": offre.url, "intitule": offre.intitule, "description": offre.description,
        "entreprise": offre.entreprise, "lieu": offre.lieu, "lat": offre.lat, "lon": offre.lon,
        "contrat": str(offre.contrat), "salaire_min": offre.salaire_min, "salaire_max": offre.salaire_max,
        "teletravail": str(offre.teletravail),
        "date_publication": offre.date_publication.isoformat() if offre.date_publication else None,
    }


def enregistrer_offre(conn, offre: Offre, empreinte: str | None, execution_id: int) -> tuple[int, bool]:
    v = _valeurs(offre)
    existante = conn.execute("SELECT id, doublon_de FROM offres WHERE source=? AND source_id=?",
                             (offre.source, offre.source_id)).fetchone()
    if existante:
        sets = ", ".join(f"{c}=:{c}" for c in _CHAMPS)
        conn.execute(f"UPDATE offres SET {sets} WHERE id=:id", {**v, "id": existante["id"]})
        conn.commit()
        return (existante["doublon_de"] or existante["id"], False)
    principale = None
    if empreinte is not None:
        principale = conn.execute("SELECT id FROM offres WHERE empreinte=? AND doublon_de IS NULL",
                                  (empreinte,)).fetchone()
    cols = ["source", "source_id", *_CHAMPS, "date_detection", "execution_detection", "empreinte", "doublon_de"]
    params = {**v, "source": offre.source, "source_id": offre.source_id, "date_detection": _maintenant(),
              "execution_detection": execution_id, "empreinte": empreinte,
              "doublon_de": principale["id"] if principale else None}
    cur = conn.execute(f"INSERT INTO offres ({', '.join(cols)}) VALUES ({', '.join(':' + c for c in cols)})", params)
    conn.commit()
    if principale:
        return (principale["id"], False)
    return (cur.lastrowid, True)


def definir_position(conn, id: int, lat: float | None, lon: float | None, lieu_verifie: bool) -> None:
    conn.execute("UPDATE offres SET lat=?, lon=?, lieu_verifie=? WHERE id=?", (lat, lon, int(lieu_verifie), id))
    conn.commit()


def marquer_filtre(conn, id: int, raisons: list[str]) -> None:
    conn.execute("UPDATE offres SET etat_filtre=?, raisons_rejet=? WHERE id=?",
                 ("ecartee" if raisons else "retenue", json.dumps(raisons, ensure_ascii=False), id))
    conn.commit()


def offres_a_noter(conn, limite: int) -> list[sqlite3.Row]:
    if limite <= 0:
        return []
    return conn.execute(
        "SELECT * FROM offres WHERE etat_filtre='retenue' AND doublon_de IS NULL AND score IS NULL AND source != 'manuelle' "
        "ORDER BY date_detection DESC, id DESC LIMIT ?", (limite,)).fetchall()


def enregistrer_notation(conn, id: int, notation: Notation, cout_usd: float) -> None:
    conn.execute("UPDATE offres SET score=?, notation_json=?, note_le=?, cout_usd=? WHERE id=?",
                 (notation.score, notation.model_dump_json(), _maintenant(), cout_usd, id))
    conn.commit()


def nb_notations_du_jour(conn, jour: date) -> int:
    return conn.execute("SELECT COUNT(*) FROM offres WHERE note_le LIKE ?", (jour.isoformat() + "%",)).fetchone()[0]


def lister_offres(conn, statut: Statut | None = None, score_min: int | None = None,
                  source: str | None = None, depuis: date | None = None, tri: str = "score",
                  contrat: str | None = None) -> list[sqlite3.Row]:
    req = "SELECT * FROM offres WHERE etat_filtre='retenue' AND doublon_de IS NULL"
    params: list = []
    if contrat:  # contrat de l'offre, ou relevé par Claude quand la source ne le donne pas
        req += (" AND (contrat=? OR (contrat='INCONNU' AND json_valid(notation_json) "
                "AND upper(json_extract(notation_json, '$.contrat'))=?))")
        params += [contrat, contrat]
    if statut is not None:
        req += " AND statut=?"
        params.append(str(statut))
    if score_min is not None:
        req += " AND score>=?"
        params.append(score_min)
    if source:
        req += " AND (source=? OR id IN (SELECT doublon_de FROM offres WHERE source=?))"
        params += [source, source]
    if depuis is not None:
        req += " AND date_detection>=?"
        params.append(depuis.isoformat())
    if tri == "date":
        req += " ORDER BY date_detection DESC, id DESC"
    else:
        req += " ORDER BY score IS NULL, score DESC, date_detection DESC, id DESC"
    return conn.execute(req, params).fetchall()


def lister_ecartees(conn) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM offres WHERE etat_filtre='ecartee' AND doublon_de IS NULL "
                        "ORDER BY date_detection DESC, id DESC").fetchall()


def obtenir_offre(conn, id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM offres WHERE id=?", (id,)).fetchone()


def urls_offre(conn, id: int) -> list[tuple[str, str]]:
    rows = conn.execute("SELECT source, url FROM offres WHERE id=? OR doublon_de=? ORDER BY id", (id, id)).fetchall()
    return [(r["source"], r["url"]) for r in rows]


def changer_statut(conn, id: int, statut: Statut) -> None:
    conn.execute("UPDATE offres SET statut=? WHERE id=?", (str(statut), id))
    conn.commit()


def offres_pour_email(conn, seuil: int) -> list[sqlite3.Row]:
    """Offres principales retenues, notées au-dessus du seuil et jamais envoyées par email."""
    return conn.execute(
        "SELECT * FROM offres WHERE doublon_de IS NULL AND etat_filtre='retenue' AND score>=? "
        "AND emailee_le IS NULL ORDER BY score DESC", (seuil,)).fetchall()


def marquer_emailees(conn, ids: list[int]) -> None:
    conn.executemany("UPDATE offres SET emailee_le=? WHERE id=?", [(_maintenant(), i) for i in ids])
    conn.commit()


def debut_execution(conn) -> int:
    cur = conn.execute("INSERT INTO executions (debut) VALUES (?)", (_maintenant(),))
    conn.commit()
    return cur.lastrowid


def fin_execution(conn, id: int, rapport: dict) -> None:
    conn.execute("UPDATE executions SET fin=?, rapport_json=? WHERE id=?",
                 (_maintenant(), json.dumps(rapport, ensure_ascii=False, default=str), id))
    conn.commit()


def derniere_execution(conn) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM executions ORDER BY id DESC LIMIT 1").fetchone()


def incrementer_compteur(conn, cle: str, jour: date) -> int:
    conn.execute("INSERT INTO compteurs (jour, cle, valeur) VALUES (?, ?, 1) "
                 "ON CONFLICT(jour, cle) DO UPDATE SET valeur = valeur + 1", (jour.isoformat(), cle))
    conn.commit()
    return lire_compteur(conn, cle, jour)


def lire_compteur(conn, cle: str, jour: date) -> int:
    r = conn.execute("SELECT valeur FROM compteurs WHERE jour=? AND cle=?", (jour.isoformat(), cle)).fetchone()
    return r[0] if r else 0


def geo_cache_get(conn, cle: str) -> tuple[float, float] | None | Literal["inconnu"]:
    r = conn.execute("SELECT lat, lon FROM geo_cache WHERE cle=?", (cle,)).fetchone()
    if r is None:
        return None
    if r["lat"] is None:
        return "inconnu"
    return (r["lat"], r["lon"])


def geo_cache_set(conn, cle: str, coords: tuple[float, float] | None) -> None:
    lat, lon = coords if coords else (None, None)
    conn.execute("INSERT OR REPLACE INTO geo_cache (cle, lat, lon) VALUES (?, ?, ?)", (cle, lat, lon))
    conn.commit()
