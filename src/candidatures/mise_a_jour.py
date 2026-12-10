"""`candidatures mettre-a-jour` : remplace le code par la dernière version publiée sur GitHub.

Ne touche jamais aux fichiers personnels (profil, CV, .env) ; la base et les journaux sont hors du dossier.
"""
import fnmatch
import io
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

import httpx

# Compte et dépôt GitHub où le projet est publié (à renseigner aussi dans install.sh et install.ps1).
DEPOT_GITHUB = "mathur04/Assistant-Candidatures"
DEPOT_NON_CONFIGURE = "VOTRE-COMPTE/"
PROTEGES = ("config/profil.yaml", "config/cv.*", "config/profils/*", "config/profil.avant-*.yaml", ".env", ".venv", ".venv/*", ".git", ".git/*",
            ".superpowers", ".superpowers/*")
MANIFESTE = ".fichiers-installes"


class MiseAJourImpossible(Exception):
    """L'archive téléchargée est inutilisable : rien n'a été modifié."""


def url_archive(depot: str) -> str:
    return f"https://github.com/{depot}/archive/refs/heads/main.zip"


def _protege(chemin: str) -> bool:
    return any(fnmatch.fnmatch(chemin, motif) for motif in PROTEGES)


def _lire_archive(zip_octets: bytes) -> dict[str, bytes]:
    """Fichiers de l'archive, chemins relatifs sans le dossier racine `<depot>-main/`."""
    try:
        z = zipfile.ZipFile(io.BytesIO(zip_octets))
        noms = [n for n in z.namelist() if not n.endswith("/")]
        racines = {n.split("/", 1)[0] for n in noms}
        if len(racines) != 1 or any("/" not in n for n in noms):
            raise MiseAJourImpossible("archive inattendue (un seul dossier racine attendu)")
        fichiers = {}
        for nom in noms:
            relatif = PurePosixPath(nom.split("/", 1)[1])
            if relatif.is_absolute() or ".." in relatif.parts:
                raise MiseAJourImpossible(f"chemin suspect dans l'archive : {nom}")
            fichiers[str(relatif)] = z.read(nom)
    except zipfile.BadZipFile as e:
        raise MiseAJourImpossible("le fichier téléchargé n'est pas une archive zip") from e
    if "pyproject.toml" not in fichiers:
        raise MiseAJourImpossible("l'archive ne contient pas le projet (pyproject.toml absent)")
    return fichiers


def appliquer_archive(zip_octets: bytes, projet: Path) -> list[str]:
    fichiers = {k: v for k, v in _lire_archive(zip_octets).items() if not _protege(k)}
    manifeste = projet / MANIFESTE
    anciens = set(manifeste.read_text(encoding="utf-8").splitlines()) if manifeste.exists() else set()
    modifies = []
    for relatif, contenu in sorted(fichiers.items()):
        cible = projet / relatif
        if cible.exists() and cible.read_bytes() == contenu:
            continue
        cible.parent.mkdir(parents=True, exist_ok=True)
        cible.write_bytes(contenu)
        modifies.append(relatif)
    for relatif in sorted(anciens - set(fichiers)):
        cible = projet / relatif
        if relatif and not _protege(relatif) and cible.is_file():
            cible.unlink()
            modifies.append(relatif)
    manifeste.write_text("\n".join(sorted(fichiers)) + "\n", encoding="utf-8")
    return modifies


def _uv() -> str:
    natif = Path.home() / ".local" / "bin" / ("uv.exe" if sys.platform == "win32" else "uv")
    return shutil.which("uv") or (str(natif) if natif.exists() else "uv")


def commande_mettre_a_jour(projet: Path, telecharger=httpx.get, executer=subprocess.run,
                           depot: str = DEPOT_GITHUB) -> int:
    if depot.startswith(DEPOT_NON_CONFIGURE):
        print("Erreur : dépôt GitHub non configuré (DEPOT_GITHUB dans src/candidatures/mise_a_jour.py).",
              file=sys.stderr)
        return 1
    try:
        r = telecharger(url_archive(depot), follow_redirects=True, timeout=120)
        r.raise_for_status()
        modifies = appliquer_archive(r.content, projet)
    except (httpx.HTTPError, MiseAJourImpossible, OSError) as e:
        print(f"Mise à jour impossible : {e}. Rien n'a été modifié, réessayez plus tard.", file=sys.stderr)
        return 1
    print(f"{len(modifies)} fichier(s) mis à jour." if modifies else "Déjà à jour.")
    try:
        executer([_uv(), "sync"], cwd=projet, check=True)
        executer([_uv(), "run", "candidatures", "installer"], cwd=projet, check=True)
    except (subprocess.CalledProcessError, OSError) as e:
        print(f"Erreur pendant la réinstallation : {e}", file=sys.stderr)
        return 1
    return 0
