"""Contrat, lieu et salaire lus dans l'intitulé et la description quand la source ne les donne pas."""
import re
from dataclasses import replace

from candidatures.modeles import Contrat, Offre
from candidatures.normalisation import normaliser

# Mots qui désignent un contrat, dans l'ordre de priorité (« Stage / alternance » → stage).
_MOTS_CONTRAT: list[tuple[Contrat, re.Pattern]] = [
    (Contrat.STAGE, re.compile(r"\b(stage|stages|stagiaire|stagiaires|internship|intern|pfe)\b")),
    (Contrat.ALTERNANCE, re.compile(r"\b(alternance|alternant|alternante|apprenti|apprentie|apprentissage|"
                                    r"work study)\b")),
    (Contrat.CDD, re.compile(r"\b(cdd|duree determinee|fixed term|temporary)\b")),
    (Contrat.CDI, re.compile(r"\b(cdi|duree indeterminee|permanent)\b")),
    (Contrat.INTERIM, re.compile(r"\b(interim|interimaire)\b")),
    (Contrat.FREELANCE, re.compile(r"\b(freelance|independant)\b")),
]

# Seuls les champs étiquetés de la description comptent : une mention libre (« embauché en CDI ») ne suffit pas.
_CHAMP_CONTRAT = re.compile(r"^\s*(?:type de contrat|contrat|contract type|type of contract)\s*:\s*(.{1,80})$",
                            re.I | re.M)
_CHAMP_LIEU = re.compile(r"^\s*(?:ville|localisation|lieu de travail|lieu)\s*:\s*(.+?)\s*\.?\s*$", re.I | re.M)

_NOMBRE = r"(\d{1,3}(?:[   .]?\d{3})*|\d+)"
_UNITE = r"\s*([kK])?\s*(?:€|euros?\b)?"
_FOURCHETTE = re.compile(_NOMBRE + r"\s*([kK])?\s*(?:€|euros?)?\s*(?:et|à|a|-|–)\s*" + _NOMBRE
                         + r"\s*([kK])?\s*(?:€|euros?\b)")
_SEUL = re.compile(_NOMBRE + r"\s*([kK])?\s*(?:€|euros?\b)")
_MENSUEL = re.compile(r"^.{0,25}?(mois|mensuel|/\s*m\b)", re.I | re.S)
SALAIRE_MIN, SALAIRE_MAX = 15_000, 250_000


def _contrat_du_texte(texte: str) -> Contrat | None:
    t = normaliser(texte)
    for contrat, motif in _MOTS_CONTRAT:
        if motif.search(t):
            return contrat
    return None


def contrat_depuis_texte(intitule: str, description: str) -> Contrat | None:
    """Contrat lu dans l'intitulé, sinon dans un champ « Type de contrat : … » de la description."""
    if c := _contrat_du_texte(intitule):
        return c
    for m in _CHAMP_CONTRAT.finditer(description or ""):
        if c := _contrat_du_texte(m.group(1)):
            return c
    return None


def lieu_depuis_texte(description: str) -> str | None:
    """Lieu lu dans un champ « Ville : … », « Localisation : … » ou « Lieu de travail : … »."""
    for m in _CHAMP_LIEU.finditer(description or ""):
        lieu = m.group(1).strip()
        if 0 < len(lieu) <= 80:
            return lieu
    return None


def _montant(nombre: str, kilo: bool) -> int:
    valeur = int(re.sub(r"\D", "", nombre))
    return valeur * 1000 if kilo else valeur


def _plausible(*montants: int) -> bool:
    return all(SALAIRE_MIN <= m <= SALAIRE_MAX for m in montants)


def salaire_depuis_texte(description: str) -> tuple[int, int] | None:
    """Salaire annuel brut (min, max) ; les montants mensuels et les primes sont ignorés."""
    texte = description or ""
    for m in _FOURCHETTE.finditer(texte):
        if _MENSUEL.match(texte, m.end()):
            continue
        k1, k2 = bool(m.group(2)), bool(m.group(4))
        bas = _montant(m.group(1), k1 or (k2 and int(re.sub(r"\D", "", m.group(1))) < 1000))
        haut = _montant(m.group(3), k2)
        if _plausible(bas, haut) and bas <= haut:
            return bas, haut
    for m in _SEUL.finditer(texte):
        if _MENSUEL.match(texte, m.end()):
            continue
        v = _montant(m.group(1), bool(m.group(2)))
        if _plausible(v):
            return v, v
    return None


def enrichir(offre: Offre) -> Offre:
    """Copie de l'offre complétée : le contrat de l'intitulé prime ; lieu et salaire fournis jamais remplacés."""
    changements: dict = {}
    contrat_titre = _contrat_du_texte(offre.intitule)
    if contrat_titre:
        changements["contrat"] = contrat_titre
    elif offre.contrat == Contrat.INCONNU and (c := contrat_depuis_texte("", offre.description)):
        changements["contrat"] = c
    if not offre.lieu and (lieu := lieu_depuis_texte(offre.description)):
        changements["lieu"] = lieu
    if offre.salaire_min is None and offre.salaire_max is None and (s := salaire_depuis_texte(offre.description)):
        changements["salaire_min"], changements["salaire_max"] = s
    return replace(offre, **changements) if changements else replace(offre)
