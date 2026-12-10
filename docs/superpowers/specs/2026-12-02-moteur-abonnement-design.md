# Moteur IA « abonnement » (Claude Code) — design

## Pourquoi
L'utilisateur a un abonnement Claude **Pro** et ne veut pas acheter de crédits API. L'app doit pouvoir faire ses trois usages de l'IA (notation, lecture des pages carrières, découverte d'entreprises) via la commande `claude -p` de Claude Code, comptée dans l'abonnement.

## Objectifs
- Réglage `MOTEUR_IA` dans `.env` : `abonnement` (Claude Code) ou `api` (clé API, comportement actuel inchangé). Défaut du code : `api` ; le `.env` de l'utilisateur passe à `abonnement`.
- Ménager le quota Pro : notation **par lots de 15 offres** en un appel ; lecture de page seulement si elle a changé (déjà le cas) ; découverte une fois par semaine.
- Scans ramenés à **8h, 13h, 18h** (au lieu de 7/10/13/16/19), quel que soit le moteur.

## Non-objectifs / anti-objectifs
- Pas de file d'attente ni de reprise fine : un lot qui échoue est simplement reporté au scan suivant (offres restées non notées).
- L'app ne doit jamais planter ni boucler si le quota est épuisé ou si Claude Code n'est pas connecté.

## Approches considérées
1. Un appel par offre via Claude Code : simple, mais ~40 k jetons de contexte par appel ⇒ quota Pro épuisé vite.
2. Lots via Claude Code uniquement (remplace l'API).
3. **Retenue (choix de l'utilisateur)** : les deux moteurs, au choix dans `.env`, l'abonnement notant par lots.

## Conception
- Nouveau module `claude_code.py` : `appeler(prompt, systeme, schema, modele, outils=())` lance
  `claude -p --output-format json --json-schema <schéma pydantic> --model <alias> --tools <outils|""> --setting-sources "" --no-session-persistence --system-prompt <systeme>`,
  sans `ANTHROPIC_API_KEY` dans l'environnement, depuis un dossier temporaire, avec un délai max (300 s, 900 s pour la découverte).
  Lit `structured_output` et le valide avec le modèle pydantic ; renvoie aussi `total_cost_usd` (affiché comme « équivalent », pas compté comme dépense).
  Erreurs (binaire absent, non connecté, quota atteint, délai, JSON invalide) ⇒ exception `ClaudeCodeIndisponible` avec un message lisible ; « quota » reconnu dans le message ⇒ `QuotaAtteint` (sous-classe), qui arrête les autres appels IA du scan en cours.
- Modèles : `haiku` pour notation et extraction, `sonnet` pour la découverte (outil `WebSearch` autorisé, résultat directement au format `ResultatDecouverte`, plus besoin de l'étape « structurer »).
- Notation par lots : `noter_lot(offres) -> dict[id, Notation]`, réponse `{notes: [{id, score, explication, points_forts, points_faibles…}]}` ; une offre absente de la réponse reste non notée. Le plafond quotidien compte les offres notées.
- Chemin du binaire : `CLAUDE_BIN` (défaut : `shutil.which("claude")`) ; l'installateur ajoute `/opt/homebrew/bin` et `/usr/local/bin` au PATH des tâches launchd.
- Interface : le scan affiche « Moteur : abonnement » ; en cas de quota atteint, « Quota Claude atteint : reprise au prochain scan ».

## Laissé au constructeur
- La forme exacte des invites de notation par lot, l'ordre des champs, le découpage des fonctions entre `notation.py` et `claude_code.py`.
- Les tests simulent le binaire `claude` (faux exécutable ou `subprocess.run` remplacé) : aucun test n'appelle le vrai Claude Code ; une vérification réelle unique est faite à la fin.

## Choix faits par Claude (à corriger si besoin)
- Travail poursuivi sur la branche `feat/sources-directes` (pas encore intégrée à `main`).
- Taille de lot 15, scans 8h/13h/18h, défaut `api` dans le code.
