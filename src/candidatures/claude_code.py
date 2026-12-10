"""Appel à Claude via Claude Code (`claude -p`), compté dans l'abonnement Claude au lieu de la clé API."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TypeVar

import pydantic
from pydantic import BaseModel

M = TypeVar("M", bound=BaseModel)


class ClaudeCodeIndisponible(Exception):
    """Claude Code n'a pas pu répondre (absent, déconnecté, délai, réponse invalide)."""


class QuotaAtteint(ClaudeCodeIndisponible):
    """La limite d'usage de l'abonnement est atteinte : plus aucun appel jusqu'au prochain scan."""


def binaire_claude(chemin: str | None) -> str | None:
    """Chemin donné, sinon `claude` du PATH, sinon l'emplacement de l'installateur natif (~/.local/bin)."""
    if chemin or (chemin := shutil.which("claude")):
        return chemin
    natif = Path.home() / ".local" / "bin" / ("claude.exe" if sys.platform == "win32" else "claude")
    return str(natif) if natif.exists() else None


MOTIFS_QUOTA = ("usage limit", "limit reached", "hit your limit", "rate limit", "quota", "resets ")


def _est_quota(sortie: dict) -> bool:
    texte = str(sortie.get("result") or "").lower()
    return sortie.get("api_error_status") == 429 or any(m in texte for m in MOTIFS_QUOTA)


def appeler(invite: str, systeme: str, schema: type[M], modele: str, outils: tuple[str, ...] = (),
            delai: int = 300, binaire: str | None = None, executer=subprocess.run) -> tuple[M, float]:
    exe = binaire_claude(binaire)
    if not exe:
        raise ClaudeCodeIndisponible("Claude Code introuvable : installez-le ou renseignez CLAUDE_BIN dans .env")
    cmd = [exe, "-p", invite, "--output-format", "json", "--json-schema", json.dumps(schema.model_json_schema()),
           "--model", modele, "--tools", ",".join(outils), "--setting-sources", "", "--no-session-persistence",
           "--system-prompt", systeme]
    if outils:  # en mode -p, un outil non autorisé explicitement est refusé
        cmd.append(f"--allowedTools={','.join(outils)}")
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    try:
        with tempfile.TemporaryDirectory() as dossier:
            r = executer(cmd, capture_output=True, text=True, timeout=delai, env=env, cwd=dossier)
    except subprocess.TimeoutExpired as e:
        raise ClaudeCodeIndisponible(f"Claude Code n'a pas répondu en {delai} s") from e
    except OSError as e:
        raise ClaudeCodeIndisponible(f"Claude Code n'a pas pu être lancé : {e}") from e
    try:
        sortie = json.loads(r.stdout)
    except (json.JSONDecodeError, TypeError) as e:
        raise ClaudeCodeIndisponible(f"Réponse de Claude Code illisible : {(r.stdout or r.stderr or '')[:200]}") from e
    if sortie.get("is_error"):
        if _est_quota(sortie):
            raise QuotaAtteint(f"Quota Claude atteint : {sortie.get('result')}")
        raise ClaudeCodeIndisponible(f"Claude Code (claude) en erreur : {sortie.get('result')}")
    try:
        resultat = schema.model_validate(sortie["structured_output"])
    except (KeyError, TypeError, pydantic.ValidationError) as e:
        raise ClaudeCodeIndisponible(f"Réponse de Claude Code hors format : {e}") from e
    return resultat, float(sortie.get("total_cost_usd") or 0.0)
