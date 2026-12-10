# Moteur IA « abonnement » Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Permettre à l'app d'utiliser Claude via `claude -p` (abonnement Pro) au lieu de la clé API, pour la notation (par lots), la lecture des pages carrières et la découverte d'entreprises.

**Architecture:** Un module `claude_code.py` encapsule l'appel au binaire `claude` (sortie JSON structurée validée par pydantic). La notation, l'extraction et la découverte gagnent chacune une variante « Claude Code » ; `cli.py` choisit selon `Settings.moteur_ia`. Le scan apprend à noter par lots et à s'arrêter proprement quand le quota est atteint.

**Tech Stack:** Python 3.13, subprocess, pydantic 2, pytest. Claude Code 2.1.165 (`claude -p --output-format json --json-schema …` ; le résultat est dans `structured_output`).

**Spec:** docs/superpowers/specs/2026-12-02-moteur-abonnement-design.md

## Global Constraints
- `MOTEUR_IA` ∈ {`api`, `abonnement`} ; défaut du code `api` ; comportement `api` strictement inchangé.
- Appel : `claude -p <invite> --output-format json --json-schema <json> --model <modèle> --tools <outils ou ""> --setting-sources "" --no-session-persistence --system-prompt <système>`, environnement sans `ANTHROPIC_API_KEY`, `cwd` = dossier temporaire.
- Modèles : noms complets de `Settings` (`claude-haiku-5-5`, `claude-sonnet-5-5`) — vérifiés acceptés par le CLI.
- Délais : 300 s (notation, extraction), 900 s (découverte, outil `WebSearch`).
- Lots de notation : 15 offres. Scans : 8h, 13h, 18h.
- Coût Claude Code affiché comme « équivalent », jamais présenté comme une dépense.
- Aucun test n'appelle le vrai binaire `claude`.

## Review Focus
1. **Quota épuisé en plein scan** → les sources génériques restantes affichent « Reportée (quota Claude atteint) », la notation s'arrête, le scan finit avec le code 0 et le message « Quota Claude atteint : reprise au prochain scan ». Test : Task 3.
2. **Claude oublie ou invente un id dans un lot** → l'offre oubliée reste non notée (retentée), l'id inventé est ignoré. Test : Task 2.
3. **Claude Code absent ou déconnecté** (« Not logged in ») → message lisible, aucune exception non gérée. Test : Task 1 et Task 4.
4. **Sortie non JSON / `structured_output` absent ou invalide** → `ClaudeCodeIndisponible`, pas de plantage. Test : Task 1.
5. **Délai dépassé** (`subprocess.TimeoutExpired`) → `ClaudeCodeIndisponible`. Test : Task 1.

---

### Task 1: Appel à Claude Code

**Files:**
- Create: `src/candidatures/claude_code.py`
- Test: `tests/test_claude_code.py`

**Interfaces:**
- Produces: `appeler(invite: str, systeme: str, schema: type[BaseModel], modele: str, outils: tuple[str, ...] = (), delai: int = 300, binaire: str | None = None, executer=subprocess.run) -> tuple[BaseModel, float]` ; exceptions `ClaudeCodeIndisponible(Exception)`, `QuotaAtteint(ClaudeCodeIndisponible)` ; `binaire_claude(chemin: str | None) -> str | None` (chemin donné ou `shutil.which("claude")`).

- [ ] **Step 1: Tests** (faux `executer` renvoyant `subprocess.CompletedProcess`) :
  - `test_appel_reussi` : stdout `{"is_error": false, "structured_output": {...}, "total_cost_usd": 0.002}` → modèle validé, coût 0.002 ; la commande contient `-p`, `--json-schema`, `--model claude-haiku-5-5`, `--tools ""`(argument vide), `--setting-sources`, `--no-session-persistence` ; `env` passé sans `ANTHROPIC_API_KEY`.
  - `test_outils_transmis` : `outils=("WebSearch",)` → `--tools WebSearch`.
  - `test_non_connecte` : `is_error: true, result: "Not logged in · Please run /login"` → `ClaudeCodeIndisponible` dont le message contient « claude » et « /login ».
  - `test_quota` : `is_error: true, result: "Claude AI usage limit reached|1764770400"` et aussi `api_error_status: 429` → `QuotaAtteint`.
  - `test_sortie_invalide` : stdout `pas du json` / `structured_output` absent / champ manquant → `ClaudeCodeIndisponible`.
  - `test_delai_depasse` : `executer` lève `subprocess.TimeoutExpired` → `ClaudeCodeIndisponible`.
  - `test_binaire_absent` : `binaire_claude` renvoie None et `appeler` lève `ClaudeCodeIndisponible` (« Claude Code introuvable »).
- [ ] **Step 2:** `uv run pytest tests/test_claude_code.py -q` → Expected: FAIL (module absent).
- [ ] **Step 3:** Implémenter. Quota reconnu si `api_error_status == 429` ou si le texte contient « limit » / « quota » (insensible à la casse).
- [ ] **Step 4:** même commande → Expected: PASS.
- [ ] **Step 5:** Commit `feat: appel à Claude Code (abonnement)`.

### Task 2: Notation par lots

**Files:**
- Modify: `src/candidatures/notation.py`
- Test: `tests/test_notation.py`

**Interfaces:**
- Consumes: `appeler` (Task 1).
- Produces: `noter_lot_claude_code(modele: str, systeme: str, offres: list, appeler=appeler) -> dict[int, tuple[Notation, float]]` ; modèles `NoteOffre(id: int, score, resume, points_forts, manques)` et `NotesLot(notes: list[NoteOffre])`. Le coût de l'appel est réparti également entre les offres notées. Score borné 0–100.

- [ ] **Step 1: Tests** : `test_lot_ids_inconnus_ignores_et_oublis` (offres 1, 2, 3 ; réponse notes 1, 3, 99 → clés {1, 3}, coût 0.003 réparti 0.0015) ; `test_lot_invite_contient_chaque_offre` (l'invite contient « id : 2 » et l'intitulé de chaque offre ; le système est transmis) ; `test_lot_score_borne` (score 140 → 100).
- [ ] **Step 2:** `uv run pytest tests/test_notation.py -q` → Expected: FAIL.
- [ ] **Step 3:** Implémenter ; l'invite réutilise `_formater_offre` pour chaque offre, précédée de `### Offre id : <id>`.
- [ ] **Step 4:** → Expected: PASS.
- [ ] **Step 5:** Commit `feat: notation des offres par lots via Claude Code`.

### Task 3: Scan par lots et quota

**Files:**
- Modify: `src/candidatures/scan.py`
- Test: `tests/test_scan.py`

**Interfaces:**
- Consumes: `QuotaAtteint` (Task 1).
- Produces: `executer_scan(..., noteur_lot: Callable[[list], dict[int, tuple[Notation, float]]] | None = None, taille_lot: int = 15)` ; `RapportScan.quota_atteint: bool = False`. Si `noteur_lot` est fourni, il remplace `noteur`.

- [ ] **Step 1: Tests** :
  - `test_notation_par_lots` : 20 offres retenues, plafond 150 → `noteur_lot` appelé 2 fois (15 puis 5), 20 notées ; une offre absente du dict reste non notée et n'est pas comptée en échec.
  - `test_lot_en_erreur` : le lot lève `ClaudeCodeIndisponible` → `echecs_notation` += taille du lot, scan terminé.
  - `test_quota_pendant_extraction` : 1re source générique lève `QuotaAtteint`, 2e source générique jamais appelée, une source flux normale passe ; les deux génériques ont « Reportée (quota Claude atteint) » (aussi dans `dernier_resultat` du registre) ; `noteur_lot` jamais appelé ; `rapport.quota_atteint` vrai.
  - `test_quota_pendant_notation` : 1er lot lève `QuotaAtteint` → aucun autre lot, `quota_atteint` vrai.
- [ ] **Step 2:** `uv run pytest tests/test_scan.py -q` → Expected: FAIL.
- [ ] **Step 3:** Implémenter (une source est « générique » si `isinstance(source, SourceGenerique)`).
- [ ] **Step 4:** → Expected: PASS ; suite complète verte.
- [ ] **Step 5:** Commit `feat: scan par lots, arrêt propre au quota Claude`.

### Task 4: Extraction, découverte et branchement

**Files:**
- Modify: `src/candidatures/config.py`, `src/candidatures/sources/generique.py`, `src/candidatures/decouverte.py`, `src/candidatures/cli.py`, `src/candidatures/installer.py`, `.env.exemple`, `README.md`, `.env` (utilisateur : `MOTEUR_IA=abonnement`)
- Test: `tests/test_generique.py`, `tests/test_decouverte.py`, `tests/test_cli.py`, `tests/test_installer.py`, `tests/test_config.py`

**Interfaces:**
- Consumes: Tasks 1–3.
- Produces: `Settings.moteur_ia: Literal["api", "abonnement"] = "api"`, `Settings.claude_bin: str | None = None` ; `extraire_claude_code(modele: str, page: Page, appeler=appeler) -> tuple[ExtractionPage, float]` (même contenu d'invite et mêmes consignes que `extraire` ; `ClaudeCodeIndisponible` hors quota → `ExtractionImpossible`, `QuotaAtteint` propagé) ; `rechercher_claude_code(modele, profil, exclus, appeler=appeler) -> tuple[ResultatDecouverte, float]` (outil `WebSearch`, délai 900) ; `decouvrir` choisit selon `settings.moteur_ia` (client inutile en abonnement) ; `HEURES_SCAN = (8, 13, 18)`.

- [ ] **Step 1: Tests** :
  - config : `MOTEUR_IA=abonnement` chargé ; valeur inconnue rejetée.
  - generique : `test_extraire_claude_code` (schéma `ExtractionPage`, invite avec les liens) ; `test_extraire_claude_code_erreur` → `ExtractionImpossible` ; `QuotaAtteint` propagé.
  - decouverte : `test_decouvrir_abonnement` (faux `appeler` ; outils `("WebSearch",)`, délai 900 ; entreprises ajoutées en PROPOSEE ; aucun client).
  - cli : `preparer_sources` en abonnement sans clé API → la source générique est construite ; abonnement sans binaire `claude` → « Claude Code introuvable » ; `commande_scan` en abonnement passe un `noteur_lot`.
  - installer : heures 8, 13, 18.
- [ ] **Step 2:** `uv run pytest -q` → Expected: FAIL sur les nouveaux tests.
- [ ] **Step 3:** Implémenter ; `_afficher` écrit « coût IA » en api et « coût équivalent (abonnement, non facturé) » en abonnement, plus « Quota Claude atteint : reprise au prochain scan » si besoin ; `commande_decouvrir` n'exige la clé qu'en mode api. README : section « Utiliser son abonnement Claude » (`claude` connecté via `/login`, `MOTEUR_IA=abonnement`, quota partagé). Corriger au passage les libellés « scan quotidien (8h) ».
- [ ] **Step 4:** `uv run pytest -q` → Expected: PASS.
- [ ] **Step 5:** Commit `feat: moteur IA abonnement (extraction, découverte, réglage)`.

### Task 5: Vérification réelle

- [ ] `uv run candidatures scan` avec `MOTEUR_IA=abonnement` → Expected : code 0, sources génériques lues ou « Inchangée », offres retenues notées, coût équivalent affiché.
- [ ] `uv run candidatures decouvrir` → Expected : N entreprises proposées.
- [ ] Ajustements éventuels commités ; ledger.
