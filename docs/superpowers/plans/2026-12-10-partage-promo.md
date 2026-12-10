# Partage avec la promo — plan de réalisation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rendre l'Assistant Candidatures installable et utilisable seul par chaque apprenant du MS Manageur Énergies Nouvelles, sur Mac et Windows, avec une recherche couvrant tous les domaines de la formation, stages compris.

**Architecture :**
- Le profil gagne `Poste.domaine` et un champ `stage`, et `profil.exemple.yaml` devient le profil « énergies nouvelles » complet. L'assistant `configurer` le filtre selon les domaines choisis.
- `installer.py` génère des agents launchd (macOS) ou des tâches XML pour le Planificateur de tâches (Windows).
- `mise_a_jour.py` remplace le code à partir de l'archive GitHub sans toucher aux fichiers personnels. Deux scripts d'amorçage (`install.sh`, `install.ps1`) enchaînent le tout.

**Tech Stack :** Python 3.13, uv, pydantic 2, pytest, launchd et Planificateur de tâches Windows (XML), PowerShell, sh.

**Spec :** docs/superpowers/specs/2026-12-10-partage-promo-design.md

## Contraintes globales
- **Comportement inchangé** sur macOS pour un profil sans `stage` et sans `domaine`, et pour `MOTEUR_IA=api|abonnement`.
- **`MOTEUR_IA`** ∈ {`api`, `abonnement`, `aucun`}.
- **Horaires :** scans à 8h, 13h et 18h ; découverte le lundi à 7h30 ; page web permanente sur le port 8765.
- **Dossier de données :**
  - macOS : `~/Library/Application Support/assistant-candidatures` ;
  - Windows : `%LOCALAPPDATA%\assistant-candidatures`.
- **Jamais écrasés par une mise à jour :** `config/profil.yaml`, `config/cv.*`, `.env`, `.venv/`, `.superpowers/`.
- **Dossier d'installation :** `~/assistant-candidatures`.
- **Constante `DEPOT_GITHUB = "mathur04/Assistant-Candidatures"`**, unique, dans `mise_a_jour.py`. Les scripts d'amorçage la répètent sous la forme `REPO=`, avec un commentaire.
- **Messages utilisateur en français.** Aucun test n'appelle le réseau, `claude`, `launchctl` ni `schtasks` pour de vrai.

## Points de vigilance pour la revue
1. **Mise à jour interrompue** (réseau coupé, zip invalide) : rien n'est supprimé, et le code reste celui d'avant. Test : Task 5.
2. **Archive GitHub avec un dossier racine `<repo>-main/`** : les fichiers sont remis à la bonne place, et `config/profil.yaml` / `.env` restent intacts. Test : Task 5.
3. **Tâche Windows sans console** : elle lance `pythonw.exe -m candidatures <cmd>`, avec la sortie redirigée vers un journal. Sous pythonw, `sys.stdout` vaut None et `print` ne plante pas ; uvicorn non plus. Test : Task 1.
4. **Assistant relancé avec un profil existant** : il propose les anciennes valeurs par défaut et ne perd pas `entreprises_suivies` / `entreprises_exclues`. Test : Task 4.
5. **`MOTEUR_IA=aucun`** : le scan se termine avec le code 0, sans notation et sans source générique. `decouvrir` affiche un message clair et rend le code 1. Test : Task 3.

---

### Task 1 : Multiplateforme (données, installeur, lancement sans console)

**Fichiers :**
- Modifier : `src/candidatures/config.py` (`DATA_DIR_DEFAUT`), `src/candidatures/installer.py`, `src/candidatures/claude_code.py` (`binaire_claude`), `src/candidatures/cli.py`.
- Créer : `src/candidatures/__main__.py`.
- Tests : `tests/test_installer.py`, `tests/test_config.py`, `tests/test_claude_code.py`, `tests/test_cli.py`.

**Interfaces produites :**
- `dossier_donnees(systeme: str = sys.platform, env: Mapping = os.environ) -> Path` (Windows : `LOCALAPPDATA`, sinon `~/AppData/Local`). `DATA_DIR_DEFAUT = dossier_donnees()`.
- `executable_projet(projet: Path, systeme=sys.platform) -> list[str]` :
  - macOS : `[projet/.venv/bin/candidatures]` ;
  - Windows : `[projet\.venv\Scripts\pythonw.exe, "-m", "candidatures"]`.
- `generer_taches_windows(commande: list[str], projet: Path) -> dict[str, str]`, sur le modèle de `generer_plists`, avec trois tâches nommées `AssistantCandidatures-scan`, `-decouverte` et `-web`. Le XML suit le schéma du Planificateur de tâches :
  - `Exec/Command`, `Arguments` et `WorkingDirectory` = `projet` ;
  - `StartWhenAvailable=true` ;
  - scan : `CalendarTrigger` quotidien à 08:00, 13:00 et 18:00 ;
  - découverte : `CalendarTrigger` hebdomadaire, le lundi à 07:30 ;
  - web : `LogonTrigger`, avec `ExecutionTimeLimit` `PT0S` ;
  - `LogonType InteractiveToken`.
- `installer(projet, data_dir, systeme=sys.platform, executer=subprocess.run)` :
  - Windows : écrit les XML dans `data_dir/taches`, puis `schtasks /Create /TN <nom> /XML <fichier> /F`, et enfin `schtasks /Run` pour la tâche web ;
  - macOS : inchangé.
- `desinstaller(systeme=sys.platform, executer=subprocess.run)` : `schtasks /Delete /TN <nom> /F` sous Windows.
- `binaire_claude(chemin)` : chemin donné, sinon `shutil.which("claude")`, sinon `~/.local/bin/claude(.exe)` s'il existe.
- `__main__.py` : si `sys.stdout is None` (pythonw), redirige stdout et stderr vers `<data_dir>/logs/<commande>.log` en ajout, puis appelle `cli.main()`.

- [ ] **Étape 1 : écrire les tests.**
  - `test_dossier_donnees_windows` (`env={"LOCALAPPDATA": "C:/L"}` donne `C:/L/assistant-candidatures`) et `test_dossier_donnees_mac`.
  - `test_executable_windows_pythonw`.
  - `test_taches_windows` : XML lisible par `xml.etree`. Le scan a 3 déclencheurs (`T08:00`, `T13:00`, `T18:00`) ; la découverte a `Monday` et `T07:30` ; la tâche web a un `LogonTrigger` ; `WorkingDirectory` vaut `projet` ; l'argument de la commande scan se termine par `-m candidatures scan`.
  - `test_installer_windows_appelle_schtasks` : faux `executer`, 3 appels `/Create` puis 1 appel `/Run`.
  - `test_desinstaller_windows`.
  - `test_binaire_claude_chemin_natif` : `which` renvoie None, et un faux `~/.local/bin/claude` est trouvé (via monkeypatch de `Path.home`).
  - `test_main_sans_console` : `sys.stdout=None` et `sys.stderr=None`, `main` appelé avec `["desinstaller"]` monkeypatché, et le journal est écrit.
- [ ] **Étape 2 :** `uv run pytest tests/test_installer.py tests/test_config.py tests/test_claude_code.py -q` → Attendu : ÉCHEC.
- [ ] **Étape 3 : implémenter.** Le `print` final de `installer` dans `cli.py` ne mentionne plus « (macOS) » dans l'aide.
- [ ] **Étape 4 :** `uv run pytest -q` → Attendu : SUCCÈS.
- [ ] **Étape 5 :** commit `feat: Windows (Planificateur de tâches, données, lancement sans console)`.

### Task 2 : Profil « énergies nouvelles » et stages

**Fichiers :**
- Modifier : `src/candidatures/config.py`, `src/candidatures/notation.py`, `config/profil.exemple.yaml`.
- Tests : `tests/test_config.py`, `tests/test_notation.py`.

**Interfaces produites :**
- `Poste.domaine: str | None = None`.
- `Stage(BaseModel)` : `debut: str` (au format `AAAA-MM`, validé), `duree_mois: int` (entre 1 et 12).
- `Profil.stage: Stage | None = None`.
- `DOMAINES: dict[str, str]` dans `config.py` (clé → libellé) :
  `eolien_hydrolien`, `solaire`, `hydrogene`, `nucleaire`, `reseaux`, `stockage`, `smart_grids_flexibilite`, `efficacite_energetique`, `management_energie`, `electronique_embarquee`.
- `construire_systeme` ajoute une section `## Stage recherché` quand `profil.stage` est renseigné. Elle donne la période (début et durée) et la consigne : « pour une offre de stage, baisse fortement la note si les dates ou la durée sont incompatibles ; ne compte pas les dates pour un CDI/CDD ».

- [ ] **Étape 1 : écrire les tests.**
  - `test_profil_exemple_valide` étendu : chaque `domaine` du fichier exemple appartient à `DOMAINES` et chaque clé de `DOMAINES` a au moins un poste ; `STAGE` fait partie des contrats ; ni « stage » ni « stagiaire » dans `mots_exclus`.
  - `test_stage_format` : « 2027-13 » est rejeté.
  - `test_systeme_mentionne_stage` : début « 2027-04 » et durée 6 apparaissent dans le texte.
  - `test_systeme_sans_stage_inchange` : aucune section « Stage ».
- [ ] **Étape 2 :** `uv run pytest tests/test_config.py tests/test_notation.py -q` → Attendu : ÉCHEC.
- [ ] **Étape 3 : implémenter.**
  - Profil exemple : ville Paris 75001, `rayon_km: null`, contrats `[CDI, CDD, STAGE]`, `stage: {debut: "2027-04", duree_mois: 6}`, mots exclus = formes de l'alternance.
  - Postes par domaine, avec des synonymes FR/EN larges, en suivant les modules de la maquette.
  - Texte `recherche` neutre (« Apprenant du MS Manageur Énergies Nouvelles (ENSAM)… »).
- [ ] **Étape 4 :** `uv run pytest -q` → Attendu : SUCCÈS.
- [ ] **Étape 5 :** commit `feat: profil énergies nouvelles par domaines, recherche de stage`.

### Task 3 : Mode sans Claude

**Fichiers :**
- Modifier : `src/candidatures/config.py`, `src/candidatures/cli.py`.
- Test : `tests/test_cli.py`.

**Interfaces :**
- `moteur_ia: Literal["api", "abonnement", "aucun"]`.
- `preparer_sources` : en mode `aucun`, chaque source générique vaut « Non disponible sans Claude ».
- `commande_scan` : aucun noteur, et message « Mode sans Claude : offres filtrées mais non notées. » à la place du message sur la clé absente.
- `commande_decouvrir` : « La découverte d'entreprises a besoin de Claude (MOTEUR_IA=aucun). », code 1.

- [ ] **Étape 1 : écrire les tests.** `test_scan_mode_aucun` (code 0, message), `test_preparer_sources_aucun`, `test_decouvrir_mode_aucun`.
- [ ] **Étape 2 :** `uv run pytest tests/test_cli.py -q` → Attendu : ÉCHEC.
- [ ] **Étape 3 :** implémenter.
- [ ] **Étape 4 :** `uv run pytest -q` → Attendu : SUCCÈS.
- [ ] **Étape 5 :** commit `feat: mode sans Claude (filtres seuls)`.

### Task 4 : Assistant `candidatures configurer`

**Fichiers :**
- Créer : `src/candidatures/assistant.py`.
- Modifier : `src/candidatures/cli.py`.
- Test : `tests/test_assistant.py`.

**Interfaces produites :**
- `Reponses(BaseModel)` : `prenom`, `ville`, `code_postal`, `rayon_km: int | None`, `contrats: list[Contrat]`, `stage: Stage | None`, `domaines: list[str]`, `cv_source: Path | None`, `moteur: Literal["api", "abonnement", "aucun"]`, `cle_api: str | None`.
- `construire_profil(reponses: Reponses, exemple: dict, ancien: dict | None) -> dict` :
  - ne garde que les postes de l'exemple dont le `domaine` est choisi ;
  - mots exclus = formes de l'alternance, plus « stage » et « stagiaire » si STAGE n'est pas demandé ;
  - `recherche` rédigé : prénom, domaines (libellés), type de contrat, zone ;
  - reprend `entreprises_suivies`, `entreprises_exclues` et `salaire_min` d'`ancien` ;
  - `cv` = `config/cv<ext>`.
- `ecrire_env(chemin: Path, reponses: Reponses) -> None` : met à jour ou ajoute `MOTEUR_IA`, `ANTHROPIC_API_KEY` (mode api seulement) et `EMAIL_ACTIF=false`, en conservant les autres lignes.
- `poser_questions(demander=input, afficher=print, defauts: Reponses | None = None) -> Reponses` :
  - questions numérotées, avec la valeur par défaut entre crochets ;
  - domaines choisis par numéros séparés par des virgules, ou Entrée pour tous ;
  - la question est reposée tant que la réponse n'est pas valide.
- `reponses_depuis_profil(profil: dict, env: dict) -> Reponses` : sert à pré-remplir les réponses quand on relance l'assistant.
- `commande_configurer(projet: Path, demander=input, afficher=print) -> int` :
  - copie le CV ;
  - écrit `config/profil.yaml` (YAML, `allow_unicode`) et `.env` (créé depuis `.env.exemple` s'il manque) ;
  - affiche la suite : se connecter à Claude si besoin, puis `candidatures installer`.

- [ ] **Étape 1 : écrire les tests.**
  - `test_profil_filtre_par_domaine`.
  - `test_stage_non_demande_exclut_stage`.
  - `test_profil_genere_valide` : `Profil(**construire_profil(...))` ne lève pas d'erreur.
  - `test_reprise_ancien_profil` : `entreprises_suivies` est conservé.
  - `test_ecrire_env_conserve_autres_lignes`.
  - `test_questions_reponses_invalides_reposees` : un faux `demander` qui répond « abc » au rayon, puis « 50 ».
  - `test_questions_defauts_entree` : Entrée partout redonne les valeurs par défaut.
  - `test_commande_configurer_bout_en_bout` (dans `tmp_path`).
- [ ] **Étape 2 :** `uv run pytest tests/test_assistant.py -q` → Attendu : ÉCHEC.
- [ ] **Étape 3 :** implémenter, et ajouter la sous-commande `configurer`.
- [ ] **Étape 4 :** `uv run pytest -q` → Attendu : SUCCÈS.
- [ ] **Étape 5 :** commit `feat: assistant de configuration`.

### Task 5 : Mise à jour et scripts d'installation

**Fichiers :**
- Créer : `src/candidatures/mise_a_jour.py`, `install.sh`, `install.ps1`.
- Modifier : `src/candidatures/cli.py`.
- Test : `tests/test_mise_a_jour.py`.

**Interfaces produites :**
- `DEPOT_GITHUB`, `url_archive(depot) -> str` (`https://github.com/<depot>/archive/refs/heads/main.zip`).
- `PROTEGES = ("config/profil.yaml", ".env", ".venv", ".superpowers")`, plus `config/cv.*`.
- `appliquer_archive(zip_octets: bytes, projet: Path) -> list[str]` :
  - vérifie l'archive (zip valide qui contient `pyproject.toml`), sinon lève `MiseAJourImpossible` sans rien modifier ;
  - extrait dans un dossier temporaire, retire le dossier racine unique, puis copie dans le projet ;
  - les fichiers protégés ne sont jamais écrasés ;
  - supprime les fichiers suivis qui ont disparu de l'archive, sauf ceux qui sont protégés ;
  - renvoie la liste des fichiers modifiés.
- `commande_mettre_a_jour(projet, telecharger=httpx.get, executer=subprocess.run) -> int` : télécharge, applique, puis lance `uv sync` et `candidatures installer` via `executer`.
- `install.sh` : `set -e`, puis dans l'ordre :
  1. uv, avec `curl -LsSf https://astral.sh/uv/install.sh | sh` s'il manque ;
  2. téléchargement et extraction de l'archive dans `~/assistant-candidatures` (s'il existe déjà, mise à jour via `uv run candidatures mettre-a-jour`) ;
  3. `uv sync`, puis `uv run playwright install chromium` ;
  4. Claude Code, avec `curl -fsSL https://claude.ai/install.sh | bash` s'il manque, puis le message « lancez `claude` puis /login » ;
  5. `uv run candidatures configurer` et `uv run candidatures installer`, en lisant `/dev/tty` pour que les questions marchent même via `curl | sh` ;
  6. un message en français à chaque étape et en cas d'erreur.
- `install.ps1` : mêmes étapes, avec `irm https://astral.sh/uv/install.ps1 | iex`, `Invoke-WebRequest` + `Expand-Archive`, et `irm https://claude.ai/install.ps1 | iex`.

- [ ] **Étape 1 : écrire les tests.**
  - `test_appliquer_archive_racine_et_proteges` : zip `x-main/` contenant `pyproject.toml`, `src/a.py` et `config/profil.yaml` ; le projet a déjà son propre `config/profil.yaml`, `.env` et `config/cv.pdf`. Résultat : `src/a.py` mis à jour, et les fichiers personnels identiques.
  - `test_archive_invalide_ne_touche_rien`.
  - `test_fichier_disparu_supprime`.
  - `test_commande_mettre_a_jour_echec_reseau` : code 1 et message.
  - `test_scripts_installation_coherents` : les deux scripts contiennent le même `REPO=`/`$Repo` que `DEPOT_GITHUB` et appellent `configurer` puis `installer`. `sh -n install.sh` réussit.
- [ ] **Étape 2 :** `uv run pytest tests/test_mise_a_jour.py -q` → Attendu : ÉCHEC.
- [ ] **Étape 3 :** implémenter, et ajouter la sous-commande `mettre-a-jour`.
- [ ] **Étape 4 :** `uv run pytest -q` → Attendu : SUCCÈS.
- [ ] **Étape 5 :** commit `feat: mise à jour en une commande et scripts d'installation Mac/Windows`.

### Task 6 : Grands groupes élargis, profil de l'auteur, code partageable

**Fichiers :**
- Modifier : `config/grands_groupes.yaml`, `pyproject.toml`, `tests/test_config.py`, `tests/test_flux.py`, `docs/superpowers/plans/2026-12-01-sources-directes.md`, `README.md`, `.env.exemple`, `CLAUDE.md` si nécessaire.
- Modifier aussi `config/profil.yaml`, fichier personnel non suivi par git.

- [ ] **Étape 1 :** pour chaque candidat (RTE, Enedis, Vestas, Siemens Gamesa, Air Liquide, Framatome, Schneider Electric, Dalkia, et d'autres si besoin), trouver l'URL de la page carrières et l'outil. Ne garder que ceux qui ramènent des offres lors d'un essai réel (sources flux/ATS) ou d'une lecture réelle (générique, en mode abonnement).
- [ ] **Étape 2 : profil de l'auteur.**
  - Postes de tous les domaines, avec `domaine`.
  - Contrats CDI, CDD et STAGE, avec `stage: {debut: "2027-04", duree_mois: 6}`.
  - « stage » et « stagiaire » retirés des mots exclus.
  - Texte `recherche` : PV en priorité, ouvert aux autres domaines de la formation, et la phrase « Je cherche aussi un stage de fin d'études ».
  - `charger_profil` réussit.
- [ ] **Étape 3 : données personnelles.** aucun nom, email ni ville de l’auteur dans les fichiers suivis (vérifier avec git grep). Auteur de `pyproject.toml` : « Promo MS Manageur Énergies Nouvelles ».
- [ ] **Étape 4 : README pour débutants.** Prérequis (abonnement Claude Pro conseillé), installation Mac (une commande), installation Windows (une commande PowerShell), connexion à Claude, `configurer`, usage quotidien (http://localhost:8765), `mettre-a-jour`, `desinstaller`, FAQ : pare-feu Windows, Mac en veille, quota.
- [ ] **Étape 5 :** `uv run pytest -q` → Attendu : SUCCÈS. Commit `docs: README promo, grands groupes énergies nouvelles, données personnelles retirées`.

### Task 7 : Vérification réelle (Mac)

- [ ] Simuler une installation neuve dans le scratchpad : extraire `git archive HEAD` dans un dossier, puis `uv sync`, puis `candidatures configurer` avec des réponses tapées (via `printf … |`). Attendu : profil valide et `.env` écrit.
- [ ] Sur ce dossier simulé : `appliquer_archive` avec une archive de `HEAD`. Attendu : profil et `.env` intacts.
- [ ] Dans le vrai projet : `uv run candidatures scan`. Attendu : code 0, avec des offres retenues dans d'autres domaines que le PV.
- [ ] `uv run candidatures installer` (réinstalle les tâches, chemins inchangés). Puis `curl -s -o /dev/null -w "%{http_code}" http://localhost:8765`. Attendu : `200`.
