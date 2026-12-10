# Assistant Candidatures V1 — Scan et tri des offres : plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Un outil Python local qui, chaque jour, récupère des offres d'emploi (France Travail, Adzuna, pages carrières ATS), les dédoublonne, les filtre par règles, les fait noter par Claude, et les présente dans une page web locale + un email récapitulatif.

**Architecture:** Paquet Python `candidatures` (src layout). Une base SQLite hors du dossier synchronisé stocke offres, notations, exécutions et cache géo. Chaque source est un module indépendant renvoyant des `Offre`; `scan.py` orchestre collecte → enregistrement/dédoublonnage → géolocalisation → filtres → notation IA → email. FastAPI + Jinja2 sert la page locale. Deux agents `launchd` lancent le scan (8h) et le serveur web (à l'ouverture de session).

**Tech Stack:** Python 3.12, uv, httpx, pydantic 2, PyYAML, python-dotenv, pypdf, anthropic (SDK officiel, `client.messages.parse`), FastAPI, Jinja2, uvicorn ; tests : pytest, respx.

**Spec:** `docs/superpowers/specs/2026-12-01-scan-offres-design.md`

## Global Constraints

- Tout texte visible par l'utilisateur (page web, email, logs, README, messages CLI) est en **français**.
- Données (SQLite, logs) dans `~/Library/Application Support/assistant-candidatures/` (surchargeable par `DATA_DIR`) — **jamais** dans le dossier du projet (Synology Drive).
- Secrets uniquement dans `.env` (ignoré par git) ; `.env.exemple` versionné.
- Modèle IA par défaut `claude-haiku-5-5` (variable `MODELE_IA`) ; prix Haiku 5.5 : 0,10 $ / 1M tokens entrée, 0,50 $ / 1M sortie.
- Plafond de notations par jour : `PLAFOND_NOTATIONS=100` ; seuil email : `SEUIL_EMAIL=70` ; port web fixe : `PORT=8765`.
- Pas de lecture automatisée d'Indeed, LinkedIn, Welcome to the Jungle, HelloWork, APEC.
- Aucun code dépendant de macOS hors `installer.py` (portage NAS/Docker ultérieur).
- Une offre écartée par les filtres n'est jamais supprimée : elle garde sa ou ses raisons de rejet.
- Une source en échec ne bloque jamais les autres.

## Review Focus

1. **Offre France Travail sans nom d'entreprise** (fréquent : recruteur anonyme) → ne doit pas être fusionnée avec une autre offre au même intitulé/ville : l'empreinte inter-sources n'est calculée que si entreprise **et** ville sont renseignées. Test : Task 3.
2. **Source en panne** (clé invalide, 401/429/500, timeout, JSON inattendu) → les autres sources tournent, l'erreur est consignée dans le rapport et visible dans l'onglet « dernier scan ». Test : Task 10.
3. **Lieu d'offre inconnu ou non géocodable** (« France », « Remote », ville étrangère) → l'offre n'est pas écartée pour distance ; elle passe avec la mention « lieu non vérifié ». Test : Task 5.
4. **Échec de l'IA** (refus, sortie invalide, 429, crédit épuisé) → l'offre reste « à noter » et sera retentée au scan suivant ; le scan ne plante pas ; l'échec ne consomme pas le plafond. Test : Task 9 et Task 10.
5. **Scan relancé le même jour** → aucune offre renotée, aucun email répété : l'email ne contient que les offres détectées pour la première fois pendant cette exécution. Test : Task 10 et Task 11.

---

## Structure des fichiers

```
pyproject.toml, .gitignore, .env.exemple, README.md
config/profil.exemple.yaml            # profil d'exemple versionné ; profil.yaml réel ignoré par git
src/candidatures/
  __init__.py
  config.py        # Settings (env) + Profil (YAML, pydantic)
  modeles.py       # Offre, Contrat, Teletravail, Statut, Notation
  normalisation.py # normaliser(), tokens(), empreinte()
  db.py            # SQLite : schéma + toutes les requêtes
  geo.py           # géocodage geo.api.gouv.fr + cache + distance
  filtres.py       # evaluer()
  sources/
    __init__.py    # Protocol Source
    france_travail.py
    adzuna.py
    ats.py         # détection + 5 ATS
  notation.py      # CV, prompt, appel Claude, coût
  scan.py          # orchestration + RapportScan
  email_resume.py  # construction + envoi SMTP
  web/app.py, web/templates/*.html
  installer.py     # plists launchd
  cli.py           # candidatures scan|web|installer|desinstaller
tests/ (un fichier par module, fixtures JSON dans tests/fixtures/)
```

---

### Task 1: Squelette, configuration et profil

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `.env.exemple`, `config/profil.exemple.yaml`, `src/candidatures/__init__.py`, `src/candidatures/config.py`
- Test: `tests/test_config.py`

**Interfaces:**
- Produces:
  - `class Settings(BaseModel)`: `ft_client_id: str|None`, `ft_client_secret: str|None`, `adzuna_app_id: str|None`, `adzuna_app_key: str|None`, `anthropic_api_key: str|None`, `smtp_user: str|None`, `smtp_app_password: str|None`, `email_dest: str|None`, `email_actif: bool=True`, `modele_ia: str="claude-haiku-5-5"`, `plafond_notations: int=100`, `seuil_email: int=70`, `port: int=8765`, `data_dir: Path` (défaut `~/Library/Application Support/assistant-candidatures`), `chemin_profil: Path` (défaut `config/profil.yaml`).
  - `charger_settings(env_file: Path | None = Path(".env")) -> Settings` — lit `.env` puis l'environnement (noms en MAJUSCULES : `FT_CLIENT_ID`, `ADZUNA_APP_ID`, `ANTHROPIC_API_KEY`, `SMTP_USER`, `SMTP_APP_PASSWORD`, `EMAIL_DEST`, `EMAIL_ACTIF`, `MODELE_IA`, `PLAFOND_NOTATIONS`, `SEUIL_EMAIL`, `PORT`, `DATA_DIR`, `CHEMIN_PROFIL`) ; crée `data_dir`.
  - `class Poste(BaseModel)`: `intitule: str`, `synonymes: list[str] = []`
  - `class Lieu(BaseModel)`: `ville: str`, `code_postal: str`, `rayon_km: int = 30`, `teletravail: Literal["oui","non","partiel"] = "partiel"`
  - `class EntrepriseSuivie(BaseModel)`: `nom: str`, `url: str`
  - `class Profil(BaseModel)`: `postes: list[Poste]` (≥1), `mots_cles_obligatoires: list[str] = []`, `mots_exclus: list[str] = []`, `lieu: Lieu`, `contrats: list[Contrat]` (≥1 ; `Contrat` défini en Task 2 — définir l'enum dans `modeles.py` dès cette tâche), `salaire_min: int | None = None` (brut annuel €), `entreprises_suivies: list[EntrepriseSuivie] = []`, `entreprises_exclues: list[str] = []`, `cv: Path`, `recherche: str = ""`
  - `charger_profil(chemin: Path) -> Profil` — erreur `ProfilInvalide(message en français)` si fichier absent ou invalide.

- [ ] **Step 1:** `git init`, `uv init --package --name candidatures`, dépendances listées dans Tech Stack ; `.gitignore` : `.env`, `config/profil.yaml`, `config/cv.*`, `.venv/`, `__pycache__/`. Script console `candidatures = "candidatures.cli:main"`.
- [ ] **Step 2: Tests**

```python
def test_profil_exemple_valide():
    p = charger_profil(Path("config/profil.exemple.yaml"))
    assert p.postes and p.lieu.rayon_km > 0

def test_profil_sans_poste_refuse(tmp_path):
    f = tmp_path / "p.yaml"; f.write_text("postes: []\nlieu: {ville: Lyon, code_postal: '69001'}\ncontrats: [CDI]\ncv: cv.pdf\n")
    with pytest.raises(ProfilInvalide): charger_profil(f)

def test_settings_defauts(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "d"))
    s = charger_settings(env_file=None)
    assert s.modele_ia == "claude-haiku-5-5" and s.plafond_notations == 100 and s.seuil_email == 70 and s.port == 8765
    assert (tmp_path / "d").is_dir()
```

- [ ] **Step 3:** `uv run pytest tests/test_config.py -v` → FAIL.
- [ ] **Step 4:** Implémenter `config.py` et `config/profil.exemple.yaml` (exemple commenté en français, chaque champ expliqué), `.env.exemple` avec toutes les variables.
- [ ] **Step 5:** `uv run pytest tests/test_config.py -v` → PASS.
- [ ] **Step 6:** `git add -A && git commit -m "feat: squelette, configuration et profil"`

---

### Task 2: Modèles et base SQLite

**Files:**
- Create: `src/candidatures/modeles.py`, `src/candidatures/db.py`
- Test: `tests/test_db.py`

**Interfaces:**
- Produces (`modeles.py`):
  - `class Contrat(StrEnum)`: `CDI, CDD, INTERIM, ALTERNANCE, STAGE, FREELANCE, INCONNU`
  - `class Teletravail(StrEnum)`: `AUCUN, PARTIEL, TOTAL, INCONNU`
  - `class Statut(StrEnum)`: `NOUVELLE="nouvelle", INTERESSE="interesse", IGNOREE="ignoree", POSTULE="postule"`
  - `@dataclass class Offre`: `source: str, source_id: str, url: str, intitule: str, description: str, entreprise: str|None=None, lieu: str|None=None, lat: float|None=None, lon: float|None=None, contrat: Contrat=INCONNU, salaire_min: int|None=None, salaire_max: int|None=None, teletravail: Teletravail=INCONNU, date_publication: datetime|None=None`
  - `class Notation(BaseModel)`: `score: int, resume: str, points_forts: list[str], manques: list[str]`
- Produces (`db.py`), tous prenant `conn: sqlite3.Connection` (row_factory `sqlite3.Row`) :
  - `connecter(chemin: Path) -> Connection` (crée le schéma si besoin, `PRAGMA journal_mode=WAL`)
  - `enregistrer_offre(conn, offre: Offre, empreinte: str | None, execution_id: int) -> tuple[int, bool]` — (id de l'offre principale, est_nouvelle). Même `(source, source_id)` → met à jour les champs, `False`. Sinon, si `empreinte` non nulle et égale à celle d'une offre principale → insère une ligne avec `doublon_de=<id principal>`, renvoie `(id principal, False)`. Sinon insère, `True`. Les nouvelles lignes reçoivent `date_detection=now`, `execution_detection=execution_id`, `statut='nouvelle'`.
  - `definir_position(conn, id, lat, lon, lieu_verifie: bool)`
  - `marquer_filtre(conn, id, raisons: list[str])` — liste vide = retenue
  - `offres_a_noter(conn, limite: int) -> list[Row]` — retenues, principales, `score IS NULL`, tri `date_detection DESC`
  - `enregistrer_notation(conn, id, notation: Notation, cout_usd: float)` — remplit `score`, `notation_json`, `note_le=now`, `cout_usd`
  - `nb_notations_du_jour(conn, jour: date) -> int`
  - `lister_offres(conn, statut: Statut|None=None, score_min: int|None=None, source: str|None=None, depuis: date|None=None) -> list[Row]` — principales retenues, `date_detection >= depuis`, tri score DESC NULLS LAST
  - `lister_ecartees(conn) -> list[Row]`
  - `obtenir_offre(conn, id) -> Row | None`
  - `urls_offre(conn, id) -> list[tuple[str, str]]` — (source, url) de l'offre et de ses doublons
  - `changer_statut(conn, id, statut: Statut)`
  - `offres_pour_email(conn, execution_id: int, seuil: int) -> list[Row]` — principales, détectées pendant `execution_id`, `score >= seuil`
  - `debut_execution(conn) -> int`, `fin_execution(conn, id, rapport: dict)`, `derniere_execution(conn) -> Row | None`
  - `geo_cache_get(conn, cle: str) -> tuple[float,float] | None | Literal["inconnu"]`, `geo_cache_set(conn, cle, coords: tuple[float,float] | None)`

- [ ] **Step 1: Tests**

```python
def test_meme_source_meme_id_pas_de_doublon(conn, offre):
    e = debut_execution(conn)
    id1, n1 = enregistrer_offre(conn, offre, "h1", e)
    id2, n2 = enregistrer_offre(conn, replace(offre, intitule="Modifié"), "h1", e)
    assert (id1, n1, n2) == (id2, True, False)
    assert obtenir_offre(conn, id1)["intitule"] == "Modifié"

def test_empreinte_identique_rattache_doublon(conn, offre):
    e = debut_execution(conn)
    id1, _ = enregistrer_offre(conn, offre, "h1", e)
    id2, nouvelle = enregistrer_offre(conn, replace(offre, source="adzuna", source_id="z9", url="https://z"), "h1", e)
    assert id2 == id1 and not nouvelle
    assert len(urls_offre(conn, id1)) == 2 and len(lister_offres(conn)) <= 1

def test_offres_a_noter_exclut_ecartees_et_notees(conn, offre): ...
    # 3 offres : une écartée, une notée, une retenue non notée → seule la dernière est renvoyée

def test_offres_pour_email_seulement_execution_courante(conn, offre): ...
    # offre notée 90 détectée en exécution 1 → absente de offres_pour_email(conn, 2, 70)
```

- [ ] **Step 2:** `uv run pytest tests/test_db.py -v` → FAIL.
- [ ] **Step 3:** Implémenter `modeles.py` et `db.py` (schéma : tables `offres` avec `UNIQUE(source, source_id)` et index sur `empreinte`, `executions`, `geo_cache`).
- [ ] **Step 4:** `uv run pytest tests/test_db.py -v` → PASS.
- [ ] **Step 5:** `git commit -am "feat: modèles et base SQLite"`

---

### Task 3: Normalisation et empreinte

**Files:**
- Create: `src/candidatures/normalisation.py`
- Test: `tests/test_normalisation.py`

**Interfaces:**
- Produces:
  - `normaliser(texte: str) -> str` — minuscules, sans accents (NFKD), ponctuation → espace, retire `h/f`, `f/h`, `(h/f)`, `m/f`, espaces compactés.
  - `tokens(texte: str) -> set[str]` — mots de `normaliser(texte)`.
  - `empreinte(offre: Offre) -> str | None` — `sha1(normaliser(intitule)|normaliser(entreprise)|normaliser(ville))` ; ville = partie avant tout chiffre/tiret/parenthèse de `offre.lieu` ; **`None` si entreprise ou ville vide**.

- [ ] **Step 1: Tests**

```python
def test_normaliser():
    assert normaliser("Développeur·se Python (H/F) – Senior!") == "developpeur se python senior"

def test_empreinte_identique_entre_sources():
    a = Offre("france_travail","1","u","Développeur Python H/F","d",entreprise="ACME",lieu="69 - Lyon")
    b = Offre("adzuna","2","v","developpeur python","d",entreprise="Acme",lieu="Lyon, Rhône")
    assert empreinte(a) == empreinte(b) is not None

def test_pas_empreinte_sans_entreprise():   # Review Focus 1
    assert empreinte(Offre("france_travail","1","u","Dev","d",entreprise=None,lieu="Lyon")) is None
```

Note : `"69 - Lyon"` doit donner la ville `lyon` (retirer un préfixe numérique de département) — l'implémenteur gère ce format France Travail.

- [ ] **Step 2:** pytest → FAIL. **Step 3:** implémenter. **Step 4:** pytest → PASS.
- [ ] **Step 5:** `git commit -am "feat: normalisation et empreinte de dédoublonnage"`

---

### Task 4: Géolocalisation

**Files:**
- Create: `src/candidatures/geo.py`
- Test: `tests/test_geo.py`

**Interfaces:**
- Consumes: `geo_cache_get/set` (Task 2), `normaliser` (Task 3).
- Produces:
  - `distance_km(a: tuple[float,float], b: tuple[float,float]) -> float` (haversine)
  - `class Geocodeur`: `__init__(self, conn, http: httpx.Client)` ; `commune(self, ville: str, code_postal: str | None = None) -> Commune | None` où `Commune = NamedTuple(nom, code_insee, lat, lon)` ; `localiser(self, texte_lieu: str | None) -> tuple[float,float] | None`.
  - API : `GET https://geo.api.gouv.fr/communes?nom=<ville>&codePostal=<cp>&fields=nom,code,centre,population&boost=population&limit=1` (`centre.coordinates` = `[lon, lat]`).
  - `localiser` : extrait la ville (même règle qu'`empreinte`), interroge l'API, met en cache le résultat **y compris l'échec** (clé = ville normalisée). Textes « France », « Remote », « Télétravail », vides → `None` sans appel réseau.

- [ ] **Step 1: Tests** (respx pour simuler l'API)

```python
def test_distance_lyon_paris():
    assert 390 < distance_km((45.76, 4.84), (48.86, 2.35)) < 400

def test_localiser_utilise_cache(conn, respx_mock):
    route = respx_mock.get(url__startswith="https://geo.api.gouv.fr/communes").respond(json=[{"nom":"Lyon","code":"69123","centre":{"coordinates":[4.84,45.76]}}])
    g = Geocodeur(conn, httpx.Client())
    assert g.localiser("69 - Lyon") == (45.76, 4.84)
    g.localiser("Lyon"); assert route.call_count == 1

def test_localiser_remote_sans_appel(conn, respx_mock):
    assert Geocodeur(conn, httpx.Client()).localiser("Remote") is None
```

- [ ] **Step 2–4:** FAIL → implémenter → PASS.
- [ ] **Step 5:** `git commit -am "feat: géolocalisation avec cache"`

---

### Task 5: Filtres par règles

**Files:**
- Create: `src/candidatures/filtres.py`
- Test: `tests/test_filtres.py`

**Interfaces:**
- Consumes: `Profil`, `Offre`, `tokens`, `normaliser`, `distance_km`.
- Produces: `evaluer(offre: Offre, profil: Profil, position_profil: tuple[float,float] | None) -> list[str]` — liste des raisons de rejet en français (vide = retenue). Règles, toutes évaluées (on cumule les raisons) :
  1. **Intitulé** : retenue si, pour au moins un poste ou synonyme `p`, `tokens(p) ⊆ tokens(offre.intitule)`. Sinon `"Intitulé hors cible"`.
  2. **Contrat** : rejet si `offre.contrat != INCONNU` et absent de `profil.contrats` → `"Contrat <X> non recherché"`.
  3. **Distance** : seulement si `offre.lat/lon` **et** `position_profil` connus ; si distance > `rayon_km` → rejet `"À <N> km (max <R>)"`, **sauf** si `offre.teletravail == TOTAL` et `profil.lieu.teletravail != "non"`. Coordonnées inconnues → jamais rejetée pour distance.
  4. **Mots exclus** : un mot exclu (normalisé) présent comme mot entier dans l'intitulé → `"Mot exclu : <mot>"`.
  5. **Entreprise exclue** : `normaliser(entreprise)` égal à une entreprise exclue normalisée → `"Entreprise exclue"`.
  6. **Salaire** : rejet seulement si `salaire_max` connu et `< profil.salaire_min` → `"Salaire max <S> € < minimum"`.
- Les mots-clés obligatoires **ne filtrent pas** (spec §5.5).
- Produces aussi : `intitule_correspond(intitule: str, profil: Profil) -> bool` (règle 1 seule, réutilisée par la Task 8).

- [ ] **Step 1: Tests** — un test par règle, plus :

```python
def test_intitule_souple(profil):  # poste "développeur python"
    assert evaluer(offre(intitule="Développeur Python Senior H/F"), profil, LYON) == []

def test_lieu_inconnu_non_rejete(profil):  # Review Focus 3
    assert evaluer(offre(lieu="France", lat=None, lon=None), profil, LYON) == []

def test_loin_mais_full_remote_retenue(profil):
    assert evaluer(offre(lat=48.86, lon=2.35, teletravail=Teletravail.TOTAL), profil, LYON) == []

def test_raisons_cumulees(profil):
    r = evaluer(offre(intitule="Comptable", contrat=Contrat.STAGE), profil, LYON)
    assert len(r) == 2
```

- [ ] **Step 2–4:** FAIL → implémenter → PASS.
- [ ] **Step 5:** `git commit -am "feat: filtres par règles"`

---

### Task 6: Source France Travail

**Files:**
- Create: `src/candidatures/sources/__init__.py`, `src/candidatures/sources/france_travail.py`
- Test: `tests/test_france_travail.py`, `tests/fixtures/ft_token.json`, `tests/fixtures/ft_offres.json`

**Interfaces:**
- Produces (`sources/__init__.py`): `class Source(Protocol)`: `nom: str` ; `recuperer(self, profil: Profil) -> list[Offre]` (lève une exception en cas d'échec ; c'est `scan` qui l'attrape).
- Produces: `class SourceFranceTravail`: `__init__(self, client_id: str, client_secret: str, geocodeur: Geocodeur, http: httpx.Client)`, `nom = "france_travail"`.
  - Jeton : `POST https://entreprise.francetravail.fr/connexion/oauth2/access_token?realm=%2Fpartenaire`, form `grant_type=client_credentials`, `client_id`, `client_secret`, `scope="api_offresdemploiv2 o2dsoffre"`.
  - Recherche, une requête par poste (intitulé + mots-clés obligatoires dans `motsCles`) : `GET https://api.francetravail.io/partenaire/offresdemploi/v2/offres/search` avec `motsCles`, `commune=<code INSEE via geocodeur.commune(ville, cp)>`, `distance=<rayon_km>`, `publieeDepuis=3`, `range=0-149` ; paginer (`150-299`, …) tant que la réponse est 206 et pleine, maximum 3 pages. 204 = aucun résultat.
  - Mapping : `id`→source_id ; `intitule` ; `description` ; `entreprise.nom` (souvent absent → `None`) ; `lieuTravail.libelle/latitude/longitude` ; `typeContrat` (`CDI`→CDI, `CDD`→CDD, `MIS`→INTERIM, `LIB`→FREELANCE, sinon INCONNU ; `alternance: true`→ALTERNANCE) ; `salaire.libelle` via `parse_salaire_ft` ; `dateCreation` ; url = `origineOffre.urlOrigine` ou `https://candidat.francetravail.fr/offres/recherche/detail/<id>`.
  - `parse_salaire_ft(libelle: str | None) -> tuple[int|None, int|None]` — annuel brut : « Annuel de 35000.0 Euros à 40000.0 Euros » → (35000, 40000) ; « Mensuel de 2000.0 Euros sur 12 mois » → (24000, 24000) ; « Mensuel de 2000 à 2500 Euros sur 13 mois » → (26000, 32500) ; horaire ou illisible → (None, None).
  - Les fixtures reproduisent la forme documentée de l'API ; si l'implémenteur a accès à une vraie clé, il remplace les fixtures par des réponses réelles anonymisées.

- [ ] **Step 1: Tests**

```python
@pytest.mark.parametrize("libelle,attendu", [
  ("Annuel de 35000.0 Euros à 40000.0 Euros", (35000, 40000)),
  ("Mensuel de 2000.0 Euros sur 12 mois", (24000, 24000)),
  ("Horaire de 11.88 Euros", (None, None)), (None, (None, None))])
def test_parse_salaire(libelle, attendu): assert parse_salaire_ft(libelle) == attendu

def test_recuperer_mappe_les_offres(respx_mock, profil, geocodeur_factice):
    # jeton + 1 page 206 de 2 offres (une sans entreprise) → 2 Offre ; entreprise None conservé ; contrat MIS → INTERIM

def test_204_renvoie_liste_vide(...)
def test_jeton_refuse_leve_erreur(...)   # 401 sur le jeton → exception
```

- [ ] **Step 2–4:** FAIL → implémenter → PASS.
- [ ] **Step 5:** `git commit -am "feat: source France Travail"`

---

### Task 7: Source Adzuna

**Files:**
- Create: `src/candidatures/sources/adzuna.py`
- Test: `tests/test_adzuna.py`, `tests/fixtures/adzuna_page.json`

**Interfaces:**
- Produces: `class SourceAdzuna`: `__init__(self, app_id: str, app_key: str, http: httpx.Client)`, `nom = "adzuna"`.
  - Une requête par poste : `GET https://api.adzuna.com/v1/api/jobs/fr/search/<page>` avec `app_id`, `app_key`, `what=<intitulé + mots-clés obligatoires>`, `where=<ville>`, `distance=<rayon_km>`, `max_days_old=3`, `results_per_page=50`, `content-type=application/json` ; pages 1 à 3, arrêt si une page renvoie moins de 50 résultats.
  - Mapping : `id`, `title`, `description` (tronquée par Adzuna : garder tel quel), `redirect_url`, `company.display_name`, `location.display_name`, `latitude/longitude`, `salary_min/salary_max` (arrondis à l'entier ; ignorer si `salary_is_predicted == "1"`), `contract_type` (`permanent`→CDI, `contract`→CDD, sinon INCONNU), `created`.
- [ ] **Step 1: Tests** — mapping d'une page (dont salaire prédit ignoré), arrêt de pagination, 401 → exception.
- [ ] **Step 2–4:** FAIL → implémenter → PASS.
- [ ] **Step 5:** `git commit -am "feat: source Adzuna"`

---

### Task 8: Sources pages carrières (ATS)

**Files:**
- Create: `src/candidatures/sources/ats.py`
- Test: `tests/test_ats.py`, `tests/fixtures/ats_{greenhouse,lever,ashby,workable,smartrecruiters}.json`

**Interfaces:**
- Produces:
  - `detecter_ats(url: str) -> tuple[str, str] | None` — (type, identifiant) :
    - `boards.greenhouse.io/<id>` ou `job-boards.greenhouse.io/<id>` → `("greenhouse", id)`
    - `jobs.lever.co/<id>` ou `jobs.eu.lever.co/<id>` → `("lever", id)` (retenir la région eu)
    - `jobs.ashbyhq.com/<id>` → `("ashby", id)`
    - `apply.workable.com/<id>` ou `<id>.workable.com` → `("workable", id)`
    - `jobs.smartrecruiters.com/<id>` ou `careers.smartrecruiters.com/<id>` → `("smartrecruiters", id)`
    - sinon `None`
  - `class SourceATS`: `__init__(self, entreprise: EntrepriseSuivie, http: httpx.Client)` ; `nom = f"ats:{entreprise.nom}"` ; lève `ValueError` si `detecter_ats` renvoie `None` (le scan la classe « non prise en charge »).
  - Endpoints publics :
    - Greenhouse : `GET https://boards-api.greenhouse.io/v1/boards/<id>/jobs?content=true` → `jobs[]` : `id, title, absolute_url, location.name, content` (HTML échappé → texte), `updated_at`
    - Lever : `GET https://api.lever.co/v0/postings/<id>?mode=json` (ou `api.eu.lever.co`) → `[]` : `id, text, hostedUrl, categories.location, categories.commitment, descriptionPlain + lists, createdAt` (ms), `workplaceType` (`remote`→TOTAL, `hybrid`→PARTIEL, `onsite`→AUCUN)
    - Ashby : `GET https://api.ashbyhq.com/posting-api/job-board/<id>` → `jobs[]` : `id, title, jobUrl, location, employmentType, descriptionPlain, publishedAt, isRemote`
    - Workable : `GET https://apply.workable.com/api/v1/widget/accounts/<id>?details=true` → `jobs[]` : `shortcode, title, url, city, country, telecommuting, employment_type, description, published_on`
    - SmartRecruiters : `GET https://api.smartrecruiters.com/v1/companies/<id>/postings?limit=100` → `content[]` : `id, name, location.city, location.remote, typeOfEmployment.label, releasedDate` ; url `https://jobs.smartrecruiters.com/<id>/<posting id>` ; description : `GET .../postings/<posting id>` → `jobAd.sections.*.text` concaténés — **uniquement pour les offres dont l'intitulé passe déjà le filtre d'intitulé** (importer la règle 1 de `filtres` via une fonction `intitule_correspond(intitule: str, profil: Profil) -> bool` exposée par `filtres.py`) afin de limiter les appels.
  - `entreprise` = `entreprise.nom` du profil ; HTML → texte via `html.unescape` + suppression des balises (stdlib) ; contrat mappé par mots-clés (`full-time`/`permanent`/`cdi`→CDI, `contract`/`cdd`/`temporary`→CDD, `intern`/`stage`→STAGE, `apprentice`/`alternance`→ALTERNANCE, `freelance`→FREELANCE).
- [ ] **Step 1: Tests** — `detecter_ats` sur chaque forme d'URL + une URL inconnue ; une fixture par ATS → au moins une `Offre` correctement mappée (titre, url, entreprise, lieu) ; SmartRecruiters ne récupère pas la description d'une offre hors cible.
- [ ] **Step 2–4:** FAIL → implémenter → PASS.
- [ ] **Step 5:** `git commit -am "feat: sources pages carrières ATS"`

---

### Task 9: Notation par Claude

**Files:**
- Create: `src/candidatures/notation.py`
- Test: `tests/test_notation.py`

**Interfaces:**
- Consumes: `Profil`, `Notation`, ligne d'offre (`sqlite3.Row` avec `intitule, entreprise, lieu, contrat, salaire_min, salaire_max, teletravail, description`).
- Produces:
  - `lire_cv(chemin: Path) -> str` — PDF via `pypdf`, sinon lecture texte ; `ProfilInvalide` si fichier absent ou texte vide.
  - `construire_systeme(profil: Profil, cv_texte: str) -> str` — consignes en français + profil + CV. Consignes : noter 0–100 l'adéquation offre/candidat ; tenir compte des mots-clés obligatoires et du texte « ce que je cherche » ; `resume` = une phrase ; `points_forts` et `manques` = 0 à 4 éléments courts ; ne pas inventer d'informations absentes de l'offre.
  - `class NotationImpossible(Exception)`
  - `noter_offre(client: anthropic.Anthropic, modele: str, systeme: str, offre: Row) -> tuple[Notation, float]` — (notation, coût en $).
    - Appel : `client.messages.parse(model=modele, max_tokens=1024, system=[{"type":"text","text":systeme,"cache_control":{"type":"ephemeral"}}], messages=[{"role":"user","content":<offre formatée>}], output_format=Notation)`.
    - `stop_reason == "refusal"` ou `parsed_output is None` → `NotationImpossible`. Erreurs `anthropic.APIStatusError` / `anthropic.APIConnectionError` → `NotationImpossible` (message conservé).
    - Score borné à [0, 100].
  - `cout_usd(usage, modele: str) -> float` — table `PRIX = {"claude-haiku-5-5": (0.10, 0.50)}` en $/1M tokens ; les tokens lus depuis le cache sont comptés au prix d'entrée (approximation acceptable) ; modèle inconnu → 0.0 et avertissement dans le log.
- [ ] **Step 1: Tests** (client Anthropic factice : objet avec `messages.parse` qui renvoie un objet `SimpleNamespace(stop_reason=..., parsed_output=..., usage=...)`)

```python
def test_noter_offre_ok(): ...      # parsed_output Notation(score=82,...) → (notation, coût > 0)
def test_score_borne(): ...         # score 140 → 100
def test_refus_leve_notation_impossible(): ...   # Review Focus 4
def test_erreur_api_leve_notation_impossible(): ...  # parse lève anthropic.RateLimitError
def test_lire_cv_pdf(tmp_path): ...  # PDF minimal généré par pypdf → texte non vide
```

- [ ] **Step 2–4:** FAIL → implémenter → PASS.
- [ ] **Step 5:** `git commit -am "feat: notation des offres par Claude"`

---

### Task 10: Orchestration du scan et commande `scan`

**Files:**
- Create: `src/candidatures/scan.py`, `src/candidatures/cli.py`
- Test: `tests/test_scan.py`

**Interfaces:**
- Consumes: tout ce qui précède ; `envoyer_resume` (Task 11) est appelé par la CLI, pas par `executer_scan`.
- Produces:
  - `@dataclass class RapportScan`: `execution_id: int`, `par_source: dict[str, int | str]` (nombre d'offres ou message d'erreur), `non_prises_en_charge: list[str]`, `nouvelles: int`, `retenues: int`, `notees: int`, `echecs_notation: int`, `cout_usd: float`, `plafond_atteint: bool`
  - `executer_scan(conn, profil: Profil, sources: list[Source], geocodeur: Geocodeur, noteur: Callable[[Row], tuple[Notation, float]], plafond: int) -> RapportScan`. Étapes :
    1. `debut_execution`.
    2. Pour chaque source : `recuperer` dans un `try` ; exception → `par_source[nom] = "Erreur : <message>"`, on continue.
    3. Pour chaque offre : `enregistrer_offre(conn, offre, empreinte(offre), execution_id)` ; si nouvelle : coordonnées manquantes → `geocodeur.localiser(offre.lieu)` ; `definir_position(..., lieu_verifie=coords is not None)` ; `marquer_filtre(conn, id, evaluer(offre, profil, position_profil))`.
    4. Notation : `restant = plafond - nb_notations_du_jour(conn, today)` ; `offres_a_noter(conn, restant)` ; chaque `NotationImpossible` → `echecs_notation += 1`, l'offre reste à noter (ne compte pas dans le plafond).
    5. `fin_execution(conn, id, asdict(rapport))`, journal texte dans `<data_dir>/logs/scan.log`.
  - `cli.py` : `main()` (argparse) avec sous-commandes `scan`, `web`, `installer`, `desinstaller`. `scan` : charge settings + profil, construit les sources dont les clés sont présentes (source sans clé → `par_source[nom] = "Non configurée"`), une `SourceATS` par entreprise suivie (`ValueError` → `non_prises_en_charge`), le noteur (`functools.partial(noter_offre, client, modele, systeme)`), lance `executer_scan`, puis `envoyer_resume` (Task 11) si `email_actif`, affiche un résumé en français. Code de sortie 0 même si des sources ont échoué ; 1 si profil invalide.
- [ ] **Step 1: Tests** (sources et noteur factices, base temporaire)

```python
def test_source_en_echec_n_arrete_pas_les_autres(...):   # Review Focus 2
    r = executer_scan(conn, profil, [SourceQuiPlante(), SourceOK([o1])], geo, noteur_ok, 100)
    assert r.par_source["plante"].startswith("Erreur") and r.par_source["ok"] == 1 and r.nouvelles == 1

def test_echec_notation_retente_au_scan_suivant(...):     # Review Focus 4
    r1 = executer_scan(..., noteur=noteur_qui_echoue, plafond=100); assert r1.echecs_notation == 1 and r1.notees == 0
    r2 = executer_scan(..., noteur=noteur_ok, plafond=100); assert r2.notees == 1

def test_plafond_respecte(...):   # 5 offres retenues, plafond 2 → notees == 2, plafond_atteint

def test_relance_meme_jour_ne_renote_pas(...):            # Review Focus 5
    executer_scan(...); r2 = executer_scan(... mêmes offres ...)
    assert r2.nouvelles == 0 and r2.notees == 0

def test_offre_ecartee_non_notee(...)
```

- [ ] **Step 2–4:** FAIL → implémenter → PASS.
- [ ] **Step 5:** `git commit -am "feat: orchestration du scan et commande scan"`

---

### Task 11: Email récapitulatif

**Files:**
- Create: `src/candidatures/email_resume.py`
- Test: `tests/test_email.py`

**Interfaces:**
- Consumes: `offres_pour_email`, `urls_offre` (Task 2), `Settings`.
- Produces:
  - `construire_email(offres: list[Row], urls: dict[int, list[tuple[str,str]]], port: int, expediteur: str, destinataire: str) -> EmailMessage | None` — `None` si `offres` vide. Sujet : `"Assistant Candidatures : <N> nouvelle(s) offre(s) — meilleur score <S>"`. Corps HTML + texte, offres triées par score décroissant ; pour chacune : score, intitulé, entreprise (ou « Entreprise non communiquée »), lieu, contrat, résumé, points forts, manques ; **lien principal = URL de l'annonce d'origine** (première de `urls`), lien secondaire `http://localhost:<port>/offre/<id>`.
  - `envoyer_resume(conn, settings: Settings, execution_id: int) -> bool` — construit et envoie via `smtplib.SMTP_SSL("smtp.gmail.com", 465)` avec `smtp_user`/`smtp_app_password` ; renvoie `False` sans erreur si rien à envoyer ou SMTP non configuré (message dans le log).
- [ ] **Step 1: Tests**

```python
def test_aucun_email_si_rien(): assert construire_email([], {}, 8765, "a@x", "b@x") is None
def test_lien_principal_annonce_origine(): ...  # le premier lien du HTML est l'URL d'origine, localhost apparaît après
def test_tri_par_score(): ...
def test_envoyer_resume_seulement_execution_courante(conn, ...):  # Review Focus 5 — smtplib simulé ; offre d'une exécution précédente non envoyée
```

- [ ] **Step 2–4:** FAIL → implémenter → PASS.
- [ ] **Step 5:** `git commit -am "feat: email récapitulatif"`

---

### Task 12: Page web locale

**Files:**
- Create: `src/candidatures/web/__init__.py`, `src/candidatures/web/app.py`, `src/candidatures/web/templates/{base,liste,offre,ecartees,scan}.html`
- Modify: `src/candidatures/cli.py` (sous-commande `web` → `uvicorn.run(creer_app(settings), host="127.0.0.1", port=settings.port)`)
- Test: `tests/test_web.py`

**Interfaces:**
- Consumes: fonctions `db` de la Task 2.
- Produces: `creer_app(settings: Settings) -> FastAPI` (connexion SQLite ouverte par requête vers `<data_dir>/candidatures.db`). Routes :
  - `GET /` — liste via `lister_offres` ; paramètres `statut`, `score_min`, `source`, `depuis` (date) ; colonnes : score, intitulé, entreprise, lieu (+ « lieu non vérifié »), contrat, source(s), date de détection, statut ; offres non notées affichées « en attente de notation ».
  - `GET /offre/{id}` — description, notation (résumé, points forts, manques), tous les liens (`urls_offre`), boutons de statut. 404 si absente.
  - `POST /offre/{id}/statut` (form `statut`) → `changer_statut`, redirection 303 vers la page d'origine (`Referer`) ou `/`. Statut invalide → 400.
  - `GET /ecartees` — `lister_ecartees` avec raisons.
  - `GET /scan` — `derniere_execution` : par source (nombre ou erreur), entreprises non prises en charge, compteurs, coût ; « Aucun scan pour l'instant » si vide.
  - HTML rendu côté serveur, sans framework JS, CSS minimal intégré dans `base.html`, lisible en mode sombre.
- [ ] **Step 1: Tests** (`fastapi.testclient.TestClient`, base temporaire peuplée)

```python
def test_liste_triee_par_score(client): ...       # l'offre à 90 apparaît avant celle à 40
def test_filtre_score_min(client): ...
def test_changer_statut(client): r = client.post("/offre/1/statut", data={"statut":"interesse"}, follow_redirects=False); assert r.status_code == 303
def test_statut_invalide_400(client): ...
def test_offre_inexistante_404(client): ...
def test_page_scan_vide(client_base_vide): assert "Aucun scan" in client_base_vide.get("/scan").text
```

- [ ] **Step 2–4:** FAIL → implémenter → PASS.
- [ ] **Step 5:** `git commit -am "feat: page web locale"`

---

### Task 13: Installation launchd et README

**Files:**
- Create: `src/candidatures/installer.py`, `README.md`
- Modify: `src/candidatures/cli.py` (sous-commandes `installer`, `desinstaller`)
- Test: `tests/test_installer.py`

**Interfaces:**
- Produces:
  - `generer_plists(executable: Path, projet: Path, data_dir: Path) -> dict[str, bytes]` — clés `com.assistant-candidatures.scan` et `com.assistant-candidatures.web` (format `plistlib`). Scan : `ProgramArguments=[executable, "scan"]`, `WorkingDirectory=projet`, `StartCalendarInterval={Hour: 8, Minute: 0}`, stdout/stderr → `<data_dir>/logs/scan.launchd.log`. Web : `[executable, "web"]`, `RunAtLoad=True`, `KeepAlive=True`, logs → `<data_dir>/logs/web.launchd.log`.
  - `installer() / desinstaller()` — écrit les fichiers dans `~/Library/LaunchAgents/`, `launchctl bootout` (ignorer l'erreur si absent) puis `launchctl bootstrap gui/<uid> <plist>` ; désinstallation inverse. `executable` = chemin absolu de `candidatures` dans `.venv/bin`.
  - README en français : installation (`uv sync`), copie de `profil.exemple.yaml` → `profil.yaml` et du CV dans `config/`, obtention de chaque clé (France Travail : francetravail.io, créer une application, API « Offres d'emploi v2 » ; Adzuna : developer.adzuna.com ; Anthropic : console ; Gmail : mot de passe d'application), premier scan manuel, `candidatures installer`, où trouver les logs, comment désactiver l'email. Section « Si le scan automatique ne tourne pas » : vérifier `scan.launchd.log` ; si « Operation not permitted », donner à `launchd`/au terminal l'accès au dossier Synology Drive dans Réglages Système → Confidentialité et sécurité.
- [ ] **Step 1: Tests**

```python
def test_plists(tmp_path):
    p = generer_plists(Path("/x/.venv/bin/candidatures"), Path("/proj"), tmp_path)
    scan = plistlib.loads(p["com.assistant-candidatures.scan"])
    assert scan["ProgramArguments"] == ["/x/.venv/bin/candidatures", "scan"]
    assert scan["StartCalendarInterval"] == {"Hour": 8, "Minute": 0}
    web = plistlib.loads(p["com.assistant-candidatures.web"]); assert web["KeepAlive"] is True
```

- [ ] **Step 2–4:** FAIL → implémenter → PASS.
- [ ] **Step 5: Vérification de bout en bout** — `uv run pytest` (tout passe) ; `uv run candidatures scan` avec le profil d'exemple et sans clés → sort en 0 et affiche « Non configurée » pour France Travail/Adzuna ; `uv run candidatures web` puis `curl -s localhost:8765/scan` → contient le rapport.
- [ ] **Step 6:** `git commit -am "feat: installation launchd et README"`
