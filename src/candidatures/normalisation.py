"""Normalisation de texte et empreinte de dédoublonnage."""
import hashlib
import re
import unicodedata

from candidatures.modeles import Offre

_GENRE = re.compile(r"\b(h\s*/\s*f|f\s*/\s*h|m\s*/\s*f|f\s*/\s*m|h\s*/\s*f\s*/\s*x)\b")


def _sans_accents(texte: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texte) if not unicodedata.combining(c))


def normaliser(texte: str | None) -> str:
    if not texte:
        return ""
    t = _sans_accents(texte).lower()
    t = _GENRE.sub(" ", t)
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return " ".join(t.split())


def tokens(texte: str | None) -> set[str]:
    return set(normaliser(texte).split())


def extraire_ville(lieu: str | None) -> str:
    """Ville normalisée à partir d'un libellé de lieu (« 69 - Lyon », « Lyon, Rhône », « Lyon 3e »)."""
    if not lieu:
        return ""
    t = re.sub(r"^\s*\d+[A-Za-z]?\s*-\s*", "", lieu)  # préfixe département France Travail
    t = re.split(r"[,(/]|\s-\s|\d", t, maxsplit=1)[0]
    return normaliser(t)


def lien_sur(url: str | None) -> str:
    """N'autorise que les liens http(s) venant de sources externes."""
    return url if url and url.strip().lower().startswith(("http://", "https://")) else "#"


def empreinte(offre: Offre) -> str | None:
    entreprise = normaliser(offre.entreprise)
    ville = extraire_ville(offre.lieu)
    if not entreprise or not ville:
        return None
    cle = f"{normaliser(offre.intitule)}|{entreprise}|{ville}"
    return hashlib.sha1(cle.encode()).hexdigest()
