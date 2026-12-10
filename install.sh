#!/bin/sh
# Installation de l'Assistant Candidatures sur Mac. Dans le Terminal :
#   curl -fsSL https://raw.githubusercontent.com/<compte>/assistant-candidatures/main/install.sh | sh
# Relancer ce script sur une installation existante la met à jour (profil, CV et offres conservés).
set -e

REPO="mathur04/Assistant-Candidatures"   # même valeur que DEPOT_GITHUB (src/candidatures/mise_a_jour.py)
DOSSIER="$HOME/assistant-candidatures"
export PATH="$HOME/.local/bin:$PATH"

etape() { printf '\n\033[1;36m==> %s\033[0m\n' "$1"; }
echec() { printf '\n\033[1;31mErreur : %s\033[0m\n' "$1" >&2; exit 1; }

etape "1/6 Outil uv (gère Python pour l'application)"
if ! command -v uv >/dev/null 2>&1; then
  curl -LsSf https://astral.sh/uv/install.sh | sh || echec "installation de uv impossible (connexion internet ?)"
fi

if [ -f "$DOSSIER/pyproject.toml" ]; then
  etape "Installation existante trouvée dans $DOSSIER : mise à jour"
  cd "$DOSSIER" && uv run candidatures mettre-a-jour || echec "mise à jour impossible"
  printf '\nC\047est à jour. Page web : http://localhost:8765\n'
  exit 0
fi

etape "2/6 Téléchargement de l'application dans $DOSSIER"
TMP=$(mktemp -d)
curl -fsSL "https://github.com/$REPO/archive/refs/heads/main.zip" -o "$TMP/app.zip" \
  || echec "téléchargement impossible depuis github.com/$REPO"
unzip -q "$TMP/app.zip" -d "$TMP/app" || echec "archive illisible"
mv "$TMP"/app/*-main "$DOSSIER"
rm -rf "$TMP"
cd "$DOSSIER"

etape "3/6 Installation de Python et des dépendances (quelques minutes)"
uv sync || echec "uv sync a échoué"
uv run playwright install chromium || echec "installation du navigateur invisible (Chromium) impossible"

etape "4/6 Claude Code (utilise votre abonnement Claude)"
if ! command -v claude >/dev/null 2>&1 && [ ! -x "$HOME/.local/bin/claude" ]; then
  curl -fsSL https://claude.ai/install.sh | bash || printf 'Claude Code non installé : voir le README.\n'
fi

etape "5/6 Votre profil"
uv run candidatures configurer < /dev/tty || echec "configuration interrompue : relancez « cd ~/assistant-candidatures && uv run candidatures configurer »"

etape "6/6 Scans automatiques (8h, 13h, 18h) et page web"
uv run candidatures installer || echec "installation des tâches automatiques impossible"

printf '\n\033[1;32mC\047est prêt !\033[0m Page web : http://localhost:8765\n'
printf 'Si vous utilisez votre abonnement Claude : tapez « claude », puis /login, puis /exit.\n'
printf 'Premier scan maintenant : cd ~/assistant-candidatures && uv run candidatures scan\n'
open "http://localhost:8765" 2>/dev/null || true
