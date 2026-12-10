"""Mise en forme des offres pour la page : contrat, lieu, salaire, regroupement, dates, paragraphes."""
import json
import re
from datetime import datetime

from candidatures.normalisation import normaliser

LIBELLES_CONTRAT = {"CDI": "CDI", "CDD": "CDD", "STAGE": "Stage", "ALTERNANCE": "Alternance",
                    "INTERIM": "Intérim", "FREELANCE": "Freelance"}


def _notation(o) -> dict:
    try:
        n = json.loads(o["notation_json"]) if o["notation_json"] else {}
    except ValueError:
        n = {}
    return n if isinstance(n, dict) else {}


def _k(montant: int) -> str:
    v = montant / 1000
    return f"{v:g}".replace(".", ",")


def _salaire(smin: int | None, smax: int | None) -> str | None:
    if smin is None and smax is None:
        return None
    if smin is None or smax is None or smin == smax:
        return f"{_k(smin or smax)} k€/an"
    return f"{_k(smin)}–{_k(smax)} k€/an"


_PETITS_MOTS = {"de", "du", "des", "la", "le", "les", "sur", "sous", "en", "et", "l", "d", "aux"}


def _joli_lieu(lieu: str | None) -> str | None:
    """« nimes » ou « TOURS » → « Nimes », « Tours » ; une casse déjà mixte est gardée telle quelle."""
    if not lieu or not (lieu.islower() or lieu.isupper()):
        return lieu
    mots = re.split(r"(\W+)", lieu.lower())
    return "".join(m if (m in _PETITS_MOTS and i > 0) else m[:1].upper() + m[1:] for i, m in enumerate(mots))


def infos(o) -> dict:
    """Contrat, lieu et salaire à afficher : colonnes de l'offre d'abord, puis ce que Claude a relevé."""
    n = _notation(o)
    cle = o["contrat"] if o["contrat"] in LIBELLES_CONTRAT else None
    if cle is None and isinstance(n.get("contrat"), str) and n["contrat"].strip().upper() in LIBELLES_CONTRAT:
        cle = n["contrat"].strip().upper()
    return {"contrat": LIBELLES_CONTRAT.get(cle), "contrat_cle": cle,
            "lieu": _joli_lieu(o["lieu"] or n.get("lieu") or None),
            "salaire": _salaire(o["salaire_min"], o["salaire_max"]) or n.get("salaire") or None}


def regrouper(offres) -> list[dict]:
    """Une carte par couple (intitulé, entreprise) ; les autres offres identiques sont rattachées à la première."""
    cartes: dict[tuple[str, str], dict] = {}
    for o in offres:
        cle = (normaliser(o["intitule"]), normaliser(o["entreprise"]))
        if cle in cartes:
            carte = cartes[cle]
            carte["autres"].append(o)
            lieu = infos(o)["lieu"]
            if lieu and lieu not in carte["autres_lieux"] and lieu != carte["infos"]["lieu"]:
                carte["autres_lieux"].append(lieu)
        else:
            cartes[cle] = {"offre": o, "infos": infos(o), "autres": [], "autres_lieux": []}
    return list(cartes.values())


def il_y_a(iso: str | None, maintenant: datetime | None = None) -> str:
    if not iso:
        return ""
    maintenant = maintenant or datetime.now()
    try:
        d = datetime.fromisoformat(iso)
    except ValueError:
        return ""
    jours = (maintenant.date() - d.date()).days
    if jours <= 0:
        return "aujourd'hui"
    if jours == 1:
        return "hier"
    if jours <= 30:
        return f"il y a {jours} jours"
    return f"le {d:%d/%m/%Y}"


def paragraphes(texte: str | None) -> list[str]:
    """Découpe une description en paragraphes non vides, sans espaces superflus."""
    if not texte:
        return []
    blocs = re.split(r"\n\s*\n", texte.replace("\r\n", "\n"))
    return [b for b in ("\n".join(l.strip() for l in bloc.strip().split("\n")) for bloc in blocs) if b]
