# Assistant Candidatures V2 — Scan direct des sites d'entreprises : plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remplacer les agrégateurs par un scan direct des sites carrières : grands groupes via leurs flux (Talentsoft, SuccessFactors) ou le lecteur générique, PME découvertes chaque semaine par Claude et validées par l'utilisateur, scans 5 fois par jour.

**Architecture:** On étend la V1 (paquet `candidatures`). Nouvelle table `entreprises` (registre) alimentée par `config/grands_groupes.yaml`, la découverte et la saisie manuelle. Chaque entreprise suivie devient une `Source` : lecteur spécialisé (V1 ATS, Talentsoft RSS, SuccessFactors RSS) ou `SourceGenerique` (httpx/Playwright → empreinte → extraction Claude Haiku si changement). `decouverte.py` : recherche web Claude Sonnet 5.5 puis structuration Haiku.

**Tech Stack:** V1 + `playwright` (Chromium), `anthropic` (outil serveur `web_search_20260209`).

**Spec:** `docs/superpowers/specs/2026-12-01-sources-directes-design.md` (V1 : `docs/superpowers/specs/2026-12-01-scan-offres-design.md`)

## Global Constraints

- Tout texte visible par l'utilisateur en français.
- Notation : `claude-haiku-5-5` ; extraction de page : `claude-haiku-5-5` ; découverte : `claude-sonnet-5-5` (variable `MODELE_DECOUVERTE`) avec `fallbacks: "default"` (beta `server-side-fallback-2026-07-01`).
- Plafonds : `PLAFOND_NOTATIONS=150`/jour, `PLAFOND_EXTRACTIONS=60`/jour ; découverte : `max_uses` 20 recherches web, 30 entreprises proposées au plus.
- Scans launchd à 7h, 10h, 13h, 16h, 19h ; découverte le lundi à 7h30 ; pas d'email (`EMAIL_ACTIF=false` reste le réglage de l'utilisateur).
- Jamais de lecture d'Indeed, LinkedIn, Welcome to the Jungle, HelloWork, APEC : URL carrières sur ces domaines → outil `non_pris_en_charge`.
- Politesse réseau : User-Agent `assistant-candidatures/0.2 (usage personnel)`, une requête à la fois par hôte, 1 s minimum entre deux requêtes vers un même hôte.
- Navigateur Playwright installé dans son cache par défaut (`~/Library/Caches/ms-playwright`), jamais dans le projet.
- Une entreprise découverte n'est **jamais** scannée tant que l'utilisateur ne l'a pas passée en `suivie`.
- Le statut choisi dans la page web prime sur `grands_groupes.yaml` (le fichier ne fait qu'ajouter).
- Base existante migrée sans perte (ajouts de tables/colonnes seulement).

## Review Focus

1. **Page carrières qui change à chaque visite** (date du jour, compteur, jeton anti-cache dans les liens) → pas d'appel IA à chaque scan : l'empreinte ne porte que sur le texte des liens et des titres, sans chiffres. Test : Task 4.
2. **Claude invente une offre ou une URL** dans l'extraction → toute URL absente des liens réels de la page est ignorée. Test : Task 5.
3. **Plafond d'extraction atteint** → l'entreprise est sautée sans mettre à jour son empreinte, donc relue au scan suivant ; le scan continue. Test : Task 5 et Task 7.
4. **Découverte qui repropose une entreprise refusée** ou déjà suivie (nom écrit autrement, domaine identique) → écartée à la réception. Test : Task 6.
5. **Offre d'un grand groupe à l'étranger** (« Madrid, Spain », « Houston, TX », « Singapore ») → écartée « Hors de France » ; un lieu en Guyane, à La Réunion ou inconnu passe. Test : Task 2.

---

## Structure des fichiers

```
config/grands_groupes.yaml                      # nouveau : liste versionnée
src/candidatures/
  config.py          # modifié : Settings (plafonds, modèle découverte), Lieu.rayon_km optionnel
  db.py              # modifié : migration, table entreprises, compteurs d'extraction
  registre.py        # nouveau : synchro YAML/profil → table, statuts, ajout manuel
  filtres.py         # modifié : pays, filtre d'intitulé optionnel, rayon None
  sources/flux.py    # nouveau : Talentsoft + SuccessFactors (RSS)
  sources/ats.py     # modifié : detecter_outil() englobe V1 + flux + interdits
  pages.py           # nouveau : téléchargement (httpx/Playwright), texte visible, liens, empreinte
  sources/generique.py # nouveau : SourceGenerique (extraction Claude)
  decouverte.py      # nouveau : recherche web + structuration + dédoublonnage
  scan.py            # modifié : filtre_intitule par source
  cli.py             # modifié : sources depuis le registre, commande decouvrir
  installer.py       # modifié : horaires multiples + agent découverte
  web/app.py, web/templates/entreprises.html, liste.html, base.html
tests/… (un fichier par module ; fixtures réelles dans tests/fixtures/v2/)
```

Les fixtures `tests/fixtures/v2/talentsoft_voltalia.xml` et `successfactors_engie.xml` ont été récupérées en direct le 2026-12-01 et sont déjà présentes (non versionnées : à ajouter au premier commit).

---

### Task 1: Configuration, migration et registre des entreprises

**Files:**
- Modify: `src/candidatures/config.py`, `src/candidatures/db.py`, `.env.exemple`
- Create: `src/candidatures/registre.py`, `config/grands_groupes.yaml` (squelette, rempli en Task 8)
- Test: `tests/test_registre.py`, compléments dans `tests/test_config.py`

**Interfaces:**
- Produces (`config.py`): `Settings` gagne `plafond_extractions: int = 60`, `modele_decouverte: str = "claude-sonnet-5-5"`, `plafond_notations` passe à **150** ; `Lieu.rayon_km: int | None = 30` (`None` = aucune limite).
- Produces (`db.py`):
  - Migration idempotente dans `connecter` : table `entreprises(id, nom, nom_normalise UNIQUE, site, domaine, url_carrieres, categorie, outil, statut, origine, raison_decouverte, ville, taille, cree_le, dernier_scan, dernier_resultat, empreinte_page)` ; table `compteurs(jour TEXT, cle TEXT, valeur INT, PRIMARY KEY(jour, cle))`.
  - `incrementer_compteur(conn, cle: str, jour: date) -> int` (renvoie la nouvelle valeur), `lire_compteur(conn, cle, jour) -> int`.
- Produces (`registre.py`):
  - `class Categorie(StrEnum)`: `GRAND_GROUPE="grand_groupe"`, `PME="pme"` ; `class StatutEntreprise(StrEnum)`: `PROPOSEE="proposee"`, `SUIVIE="suivie"`, `REFUSEE="refusee"`, `EN_PAUSE="en_pause"`.
  - `domaine(url: str | None) -> str` (hôte sans `www.`, minuscules ; `""` si absent).
  - `ajouter_entreprise(conn, nom, url_carrieres, categorie, statut, origine, site=None, raison=None, ville=None, taille=None, outil=None) -> int | None` — `None` si `normaliser(nom)` existe déjà **ou** si le domaine de `site`/`url_carrieres` correspond à une entreprise existante (hors domaines d'hébergeurs ATS : `talent-soft.com`, `greenhouse.io`, `lever.co`, `ashbyhq.com`, `workable.com`, `smartrecruiters.com`, `myworkdayjobs.com`, `teamtailor.com`). `outil` par défaut : `detecter_outil(url_carrieres)` (Task 3 ; en Task 1, stocker `None`).
  - `synchroniser_grands_groupes(conn, chemin_yaml: Path)` — YAML : liste de `{nom, url, outil?}` ; ajoute les absents (`GRAND_GROUPE`, `SUIVIE`, origine `liste`) ; ne modifie jamais une entreprise existante.
  - `importer_profil(conn, profil)` — `entreprises_suivies` → `PME`, `SUIVIE`, origine `manuelle`, mêmes règles.
  - `changer_statut_entreprise(conn, id, statut)`, `definir_url_carrieres(conn, id, url)`, `lister_entreprises(conn, statut=None) -> list[Row]`, `noms_connus(conn) -> list[str]`, `enregistrer_resultat_scan(conn, id, resultat: str, empreinte: str | None = None)` (empreinte inchangée si `None`).
- [ ] **Step 1: Tests**

```python
def test_synchro_ajoute_sans_ecraser_statut(conn, tmp_path):
    y = tmp_path / "g.yaml"; y.write_text("- {nom: Engie, url: 'https://jobs.engie.com'}\n")
    synchroniser_grands_groupes(conn, y)
    (e,) = lister_entreprises(conn)
    changer_statut_entreprise(conn, e["id"], StatutEntreprise.EN_PAUSE)
    synchroniser_grands_groupes(conn, y)
    assert lister_entreprises(conn)[0]["statut"] == "en_pause" and len(lister_entreprises(conn)) == 1

def test_doublon_par_nom_normalise(conn):
    assert ajouter_entreprise(conn, "Sun'R", None, Categorie.PME, StatutEntreprise.PROPOSEE, "decouverte")
    assert ajouter_entreprise(conn, "SUN R", None, Categorie.PME, StatutEntreprise.PROPOSEE, "decouverte") is None

def test_doublon_par_domaine_sauf_hebergeur_ats(conn):
    ajouter_entreprise(conn, "A", "https://www.a.fr/jobs", Categorie.PME, StatutEntreprise.SUIVIE, "manuelle")
    assert ajouter_entreprise(conn, "A Energie", None, Categorie.PME, StatutEntreprise.PROPOSEE, "decouverte", site="https://a.fr") is None
    ajouter_entreprise(conn, "B", "https://b.talent-soft.com", Categorie.PME, StatutEntreprise.SUIVIE, "manuelle")
    assert ajouter_entreprise(conn, "C", "https://c.talent-soft.com", Categorie.PME, StatutEntreprise.SUIVIE, "manuelle")

def test_compteurs(conn):
    assert incrementer_compteur(conn, "extractions", date(2026,12,1)) == 1
    assert lire_compteur(conn, "extractions", date(2026,12,2)) == 0

def test_migration_base_v1_existante(tmp_path):  # base créée par le schéma V1 seul → connecter() ajoute les tables, données conservées

def test_rayon_none_accepte(): Lieu(ville="Melun", code_postal="77000", rayon_km=None)
```

- [ ] **Step 2–4:** `uv run pytest tests/test_registre.py tests/test_config.py -q` → FAIL → implémenter → PASS ; suite complète verte.
- [ ] **Step 5:** `git add -A && git commit -m "feat: registre des entreprises et migration"`

---

### Task 2: Filtres V2 (pays, intitulé optionnel, rayon libre)

**Files:**
- Modify: `src/candidatures/filtres.py`
- Test: `tests/test_filtres.py`

**Interfaces:**
- Produces: `evaluer(offre, profil, position_profil, filtre_intitule: bool = True) -> list[str]` ; `hors_de_france(lieu: str | None) -> bool`.
  - `filtre_intitule=False` → règle 1 ignorée.
  - Distance : ignorée si `profil.lieu.rayon_km is None`.
  - Pays : `hors_de_france(offre.lieu)` → raison `"Hors de France"`. Règle : `tokens(lieu)` contient un nom de pays étranger (FR et EN : espagne/spain, allemagne/germany, royaume uni/united kingdom/uk, etats unis/united states/usa, belgique/belgium, suisse/switzerland, italie/italy, portugal, pays bas/netherlands, pologne/poland, inde/india, chine/china, singapour/singapore, bresil/brazil, mexique/mexico, canada, australie/australia, maroc/morocco, emirats/uae, qatar, japon/japan, afrique du sud/south africa, chili/chile, egypte/egypt, kazakhstan, nigeria, norvege/norway, danemark/denmark, suede/sweden, irlande/ireland, grece/greece, roumanie/romania, turquie/turkey, arabie saoudite/saudi arabia, argentine/argentina, colombie/colombia, kenya, vietnam, indonesie/indonesia, philippines, coree/korea) **ou** une forme « Ville, XX » où XX est un code d'État US à deux lettres (TX, CA, NY…) **ou** un code pays ISO à deux lettres ≠ FR précédé d'une virgule (« Madrid, ES »). Les DOM-TOM (guyane, reunion, martinique, guadeloupe, mayotte, nouvelle caledonie, polynesie) et « France » ne sont jamais hors de France. Les pays multi-mots se testent sur la chaîne normalisée.
- [ ] **Step 1: Tests**

```python
@pytest.mark.parametrize("lieu", ["Madrid, Spain", "Houston, TX", "Singapore", "Berlin, Allemagne", "Lisboa, PT", "London, United Kingdom"])
def test_hors_de_france(lieu): assert hors_de_france(lieu)

@pytest.mark.parametrize("lieu", ["Lyon", "Kourou, Guyane", "Saint-Denis, La Réunion", None, "Remote", "Paris, FR", "France", "Moutiers (Moutiers, FR, 73600)"])
def test_en_france_ou_inconnu(lieu): assert not hors_de_france(lieu)

def test_sans_filtre_intitule(profil): assert evaluer(offre(intitule="Chargé d'affaires"), profil, LYON, filtre_intitule=False) == []
def test_rayon_none_pas_de_distance(profil): profil.lieu.rayon_km = None; assert evaluer(offre(lat=48.86, lon=2.35), profil, LYON) == []
def test_offre_etrangere_ecartee(profil): assert "Hors de France" in evaluer(offre(lieu="Madrid, Spain", lat=None, lon=None), profil, LYON)
```

- [ ] **Step 2–4:** FAIL → implémenter → PASS ; suite complète verte.
- [ ] **Step 5:** `git commit -am "feat: filtres pays et intitulé optionnel"`

---

### Task 3: Lecteurs Talentsoft et SuccessFactors (flux RSS) + détection d'outil

**Files:**
- Create: `src/candidatures/sources/flux.py`
- Modify: `src/candidatures/sources/ats.py`
- Test: `tests/test_flux.py` (fixtures réelles `tests/fixtures/v2/*.xml`)

**Interfaces:**
- Produces (`ats.py`): `detecter_outil(url: str | None) -> str` — un des types V1 (`greenhouse`, `lever`, `lever-eu`, `ashby`, `workable`, `smartrecruiters`), `"talentsoft"` (hôte `*.talent-soft.com`), `"successfactors"` (hôte `jobs.<x>` **non détectable** → seulement via champ `outil` du YAML), `"non_pris_en_charge"` (domaines indeed, linkedin, welcometothejungle, hellowork, apec, ou URL vide), sinon `"generique"`.
- Produces (`flux.py`):
  - `class SourceTalentsoft`: `__init__(self, nom: str, url_base: str, http)` ; `nom = nom` ; GET `<url_base>/handlers/offerRss.ashx?LCID=1036`. Item → `Offre(source=f"ent:{nom}", source_id=<idOffre de l'URL, sinon le lien>, url=link, intitule=title sans préfixe de référence « 2026-2905 - », description=html_vers_texte(description), entreprise=nom, lieu=None, date_publication=pubDate)`.
  - `class SourceSuccessFactors`: `__init__(self, nom, url_base, http)` ; pour chaque poste et synonyme du profil, GET `<url_base>/services/rss/job/?locale=fr_FR&keywords=<terme>` ; titre « Intitulé (F/H) - Ville (Ville, FR, 73600) » → `intitule` = partie avant le dernier ` - ` ou avant ` (`, `lieu` = contenu de la dernière parenthèse ; `source_id` = identifiant numérique du lien (`/1359841855/`) ; dédoublonnage par id.
  - `url_base` = schéma + hôte de l'URL carrières.
  - Le nom de la source est `ent:<nom>` pour **tous** les lecteurs d'entreprise (V1 ATS compris, via un paramètre `nom_source` ajouté à `SourceATS`, défaut inchangé `ats:<nom>` pour la compatibilité).
- [ ] **Step 1: Tests**

```python
def test_talentsoft_fixture_reelle(respx_mock):
    respx_mock.get(url__startswith="https://voltalia-career.talent-soft.com/handlers/offerRss.ashx").respond(content=FIX("talentsoft_voltalia.xml"))
    offres = SourceTalentsoft("Voltalia", "https://voltalia-career.talent-soft.com", httpx.Client()).recuperer(profil)
    assert len(offres) == 20
    o = offres[0]
    assert o.source_id == "2905" and o.intitule == "Responsable Trésorerie H/F" and o.entreprise == "Voltalia"
    assert "Garanties" in o.description and "<" not in o.description

def test_successfactors_fixture_reelle(respx_mock): # une seule réponse pour tous les termes → dédoublonnée ; 1re offre : intitule "Cheffe / Chef de chantier électricité bâtiment (F/H)", lieu contient "Moutiers", source_id "1359841855"
def test_successfactors_une_requete_par_terme(respx_mock): # profil 1 poste + 2 synonymes → 3 requêtes, keywords corrects
@pytest.mark.parametrize("url,outil", [("https://voltalia-career.talent-soft.com", "talentsoft"), ("https://jobs.lever.co/x", "lever"),
    ("https://www.welcometothejungle.com/fr/companies/x/jobs", "non_pris_en_charge"), ("https://fr.indeed.com/cmp/x", "non_pris_en_charge"),
    ("https://www.sunr.fr/recrutement", "generique"), (None, "non_pris_en_charge")])
def test_detecter_outil(url, outil): assert detecter_outil(url) == outil
```

- [ ] **Step 2–4:** FAIL → implémenter → PASS ; suite complète verte.
- [ ] **Step 5:** `git add -A && git commit -m "feat: lecteurs Talentsoft et SuccessFactors"`

---

### Task 4: Téléchargement de pages et empreinte

**Files:**
- Create: `src/candidatures/pages.py`
- Modify: `pyproject.toml` (ajout `playwright`)
- Test: `tests/test_pages.py`

**Interfaces:**
- Produces:
  - `@dataclass class Page`: `url: str`, `texte: str` (texte visible), `liens: list[tuple[str, str]]` (texte du lien, URL absolue), `titres: list[str]` (h1–h4).
  - `analyser_html(html: str, url: str) -> Page` — stdlib `html.parser` ; ignore `script`, `style`, `noscript`, `svg`, `nav`, `footer` ; URLs rendues absolues (`urljoin`) ; liens `mailto:`/`tel:`/`javascript:`/ancres seules ignorés.
  - `empreinte_page(page: Page) -> str` — sha1 de la liste triée des `normaliser(texte_lien) + " " + url sans query string` et des titres normalisés, **chiffres retirés** du texte.
  - `class Telecharger`: `__init__(self, http: httpx.Client, navigateur: Callable[[str], str] | None)` ; `page(self, url) -> Page` : httpx d'abord ; si `len(page.texte) < 500` **ou** moins de 5 liens, et `navigateur` fourni → `analyser_html(navigateur(url), url)`. Politesse : délai ≥ 1 s par hôte (horloge injectable pour les tests).
  - `navigateur_playwright() -> Callable[[str], str]` (contexte réutilisé, `wait_until="networkidle"`, timeout 30 s) + `fermer()` ; non testé unitairement (vérifié en Task 9).
- [ ] **Step 1: Tests**

```python
def test_analyser_html(): # liens absolus, script ignoré, mailto ignoré, titres extraits
def test_empreinte_stable_malgre_dates_et_compteurs():   # Review Focus 1
    a = analyser_html('<h1>Nos offres (12)</h1><p>Mis à jour le 01/12</p><a href="/o/1?t=123">Ingénieur PV</a>', "https://x.fr")
    b = analyser_html('<h1>Nos offres (13)</h1><p>Mis à jour le 02/12</p><a href="/o/1?t=999">Ingénieur PV</a>', "https://x.fr")
    assert empreinte_page(a) == empreinte_page(b)
def test_empreinte_change_si_nouvelle_offre(): ...
def test_repli_navigateur_si_page_vide(respx_mock): # httpx renvoie <div id=app></div> → navigateur factice appelé, Page issue du HTML du navigateur
def test_pas_de_repli_si_page_riche(respx_mock): ...
```

- [ ] **Step 2–4:** FAIL → implémenter → PASS ; suite complète verte.
- [ ] **Step 5:** `uv add playwright && git add -A && git commit -m "feat: téléchargement de pages et empreinte"`

---

### Task 5: Lecteur générique (extraction par Claude)

**Files:**
- Create: `src/candidatures/sources/generique.py`
- Test: `tests/test_generique.py`

**Interfaces:**
- Consumes: `Page`, `Telecharger`, `empreinte_page` (Task 4) ; `enregistrer_resultat_scan`, `incrementer_compteur`, `lire_compteur` (Task 1) ; `NotationImpossible`-style gestion d'erreurs (Task V1 9) ; `html_vers_texte` (V1).
- Produces:
  - `class OffreExtraite(BaseModel)`: `intitule: str`, `url: str`, `lieu: str | None`, `contrat: str | None`
  - `class ExtractionPage(BaseModel)`: `contient_offres: bool`, `offres: list[OffreExtraite]`, `page_suivante: str | None`
  - `extraire(client, modele: str, page: Page) -> tuple[ExtractionPage, float]` — `client.messages.parse(model, max_tokens=4096, system=<consignes>, messages=[texte visible tronqué à 30 000 caractères + liste numérotée des liens], output_format=ExtractionPage)` ; mêmes erreurs que `noter_offre` → `ExtractionImpossible`.
  - `class PlafondAtteint(Exception)`.
  - `class SourceGenerique`: `__init__(self, entreprise: Row, conn, telecharger: Telecharger, extracteur: Callable[[Page], tuple[ExtractionPage, float]], plafond_extractions: int)` ; `nom = f"ent:{entreprise['nom']}"` ; `recuperer(profil) -> list[Offre]` :
    1. `page = telecharger.page(url_carrieres)` ; `e = empreinte_page(page)` ; si `e == entreprise["empreinte_page"]` → `[]` et `enregistrer_resultat_scan(…, "Inchangée")`.
    2. Si `lire_compteur(conn, "extractions", today) >= plafond` → lève `PlafondAtteint` (empreinte **non** mise à jour).
    3. `extraction = extracteur(page)` ; `incrementer_compteur`. Si `not contient_offres` → résultat `"Aucune offre trouvée sur cette page (URL à vérifier)"`, empreinte enregistrée, `[]`.
    4. Offres dont `url` ∉ `{u for _, u in page.liens}` → ignorées (journal).
    5. Pagination : tant que `page_suivante` est un lien réel de la page et ≤ 3 pages au total, recommencer 2–4 (chaque page compte dans le plafond).
    6. Pour chaque offre (URL non déjà en base pour cette source), télécharger la page de l'offre → description = `page.texte` (tronqué à 15 000 caractères) ; échec → description vide.
    7. Construire `Offre(source=nom, source_id=url, url=url, intitule, description, entreprise=nom, lieu, contrat=contrat_depuis(contrat))` ; enregistrer l'empreinte et `"<n> offre(s)"`.
  - `cout` des extractions ajouté au rapport via un attribut `self.cout_usd`.
- [ ] **Step 1: Tests** (Telecharger et extracteur factices)

```python
def test_page_inchangee_aucun_appel_ia(conn, ...): # empreinte égale à celle en base → extracteur jamais appelé
def test_url_inventee_ignoree(conn, ...):           # Review Focus 2 : extraction renvoie 2 offres dont 1 URL absente des liens → 1 Offre
def test_plafond_atteint_empreinte_non_mise_a_jour(conn, ...):  # Review Focus 3 : compteur au plafond → PlafondAtteint, empreinte_page en base inchangée
def test_page_sans_offres_signalee(conn, ...):      # contient_offres False → dernier_resultat contient "URL à vérifier"
def test_pagination_limitee_a_3(conn, ...):         # page_suivante toujours renseignée → 3 extractions max
def test_description_depuis_page_offre(conn, ...)
def test_extraire_erreur_api(…)                    # anthropic.APIConnectionError → ExtractionImpossible
```

- [ ] **Step 2–4:** FAIL → implémenter → PASS ; suite complète verte.
- [ ] **Step 5:** `git add -A && git commit -m "feat: lecteur générique par extraction Claude"`

---

### Task 6: Découverte d'entreprises

**Files:**
- Create: `src/candidatures/decouverte.py`
- Test: `tests/test_decouverte.py`

**Interfaces:**
- Consumes: `ajouter_entreprise`, `noms_connus`, `domaine` (Task 1) ; `construire_systeme`-style profil (V1).
- Produces:
  - `class EntrepriseTrouvee(BaseModel)`: `nom: str`, `site: str | None`, `url_carrieres: str | None`, `ville: str | None`, `taille: str | None`, `raison: str`
  - `class ResultatDecouverte(BaseModel)`: `entreprises: list[EntrepriseTrouvee]`
  - `rechercher(client, modele: str, profil, exclus: list[str]) -> tuple[str, float]` — **étape 1** : `client.beta.messages.create(model=modele, max_tokens=16000, betas=["server-side-fallback-2026-07-01"], fallbacks="default", tools=[{"type": "web_search_20260209", "name": "web_search", "max_uses": 20, "user_location": {"type": "approximate", "country": "FR"}}], messages=[consigne])`. Consigne en français : entreprises françaises (startups, PME, ETI) du photovoltaïque, autoconsommation, renouvelables, stockage, bureaux d'études électriques, qui recrutent ingénieurs/chargés d'études ; toute la France ; trouver l'URL de la page carrières ; **exclure** cabinets de recrutement, intérim, agrégateurs et les noms de `exclus` ; au plus 30. Gestion `stop_reason == "pause_turn"` : renvoyer `[user, assistant(response.content)]`, au plus 5 reprises. Renvoie le texte final concaténé et le coût (prix Sonnet 5.5 : 2 $/10 $ par MTok + 10 $ / 1000 recherches, ajouter à `PRIX`).
  - `structurer(client, texte: str) -> ResultatDecouverte` — **étape 2** : `client.messages.parse(model="claude-haiku-5-5", output_format=ResultatDecouverte, …)`.
  - `decouvrir(conn, client, settings, profil) -> list[int]` — appelle 1 puis 2, limite à 30, `ajouter_entreprise(…, Categorie.PME, StatutEntreprise.PROPOSEE, "decouverte", site, raison, ville, taille)` (les `None` = doublons écartés), renvoie les ids ajoutés ; log du coût.
- [ ] **Step 1: Tests** (client factice : `beta.messages.create` puis `messages.parse`)

```python
def test_refusee_non_reproposee(conn, ...):   # Review Focus 4 : "Sun'R" refusée en base ; découverte renvoie "SUNR" et une autre avec domaine identique → 0 ajout pour elles
def test_exclus_transmis(conn, ...):           # noms connus présents dans la consigne envoyée
def test_pause_turn_reprend(…)                 # 1re réponse pause_turn, 2e end_turn → 2 appels, 2e appel contient le contenu assistant
def test_pause_turn_limite(…)                  # toujours pause_turn → 6 appels max puis texte partiel
def test_limite_30(conn, ...)
def test_fallbacks_et_outil_web(…)             # kwargs : betas, fallbacks == "default", outil web_search_20260209 max_uses 20
```

- [ ] **Step 2–4:** FAIL → implémenter → PASS ; suite complète verte.
- [ ] **Step 5:** `git add -A && git commit -m "feat: découverte hebdomadaire d'entreprises"`

---

### Task 7: Intégration au scan, CLI et launchd

**Files:**
- Modify: `src/candidatures/scan.py`, `src/candidatures/cli.py`, `src/candidatures/installer.py`
- Test: `tests/test_scan.py`, `tests/test_cli.py`, `tests/test_installer.py`

**Interfaces:**
- `executer_scan` : chaque source peut porter `filtre_intitule: bool` (attribut, défaut `True`) transmis à `evaluer` ; `PlafondAtteint` attrapé comme une erreur de source mais affiché `"Reportée (plafond d'extraction atteint)"` ; `rapport.cout_usd` inclut `getattr(source, "cout_usd", 0)`.
- `cli.preparer_sources(settings, profil, geocodeur, http, conn, client_ia, navigateur)` : synchronise `config/grands_groupes.yaml` et importe le profil, puis pour chaque entreprise `SUIVIE` : outil V1 → `SourceATS(…, nom_source=f"ent:{nom}")` ; `talentsoft` → `SourceTalentsoft` ; `successfactors` → `SourceSuccessFactors` ; `generique` → `SourceGenerique` (ignorée avec `"Clé Anthropic absente"` si pas de client) ; `non_pris_en_charge` → `non_prises_en_charge`. `filtre_intitule = (categorie == "grand_groupe")`. France Travail / Adzuna conservés tels quels (inactifs sans clé). Résultat de chaque source enregistré via `enregistrer_resultat_scan`.
- Commande `candidatures decouvrir` (charge profil + clé ; sans clé → message et code 1).
- Navigateur Playwright créé une fois par scan, seulement s'il existe au moins une entreprise `generique` suivie ; fermé en fin de scan ; si Chromium n'est pas installé → message « lancez `uv run playwright install chromium` » et repli httpx seul.
- `installer.generer_plists` : agent scan avec `StartCalendarInterval` = liste `[{Hour: h, Minute: 0} for h in (7, 10, 13, 16, 19)]` ; nouvel agent `com.assistant-candidatures.decouverte` : `[exe, "decouvrir"]`, `{Weekday: 1, Hour: 7, Minute: 30}`.
- [ ] **Step 1: Tests**

```python
def test_plafond_extraction_n_arrete_pas_le_scan(conn, profil):  # Review Focus 3 : une source lève PlafondAtteint, l'autre renvoie une offre → par_source "Reportée…", offre enregistrée
def test_filtre_intitule_desactive_pour_pme(conn, profil):       # source PME avec "Chargé d'affaires" retenue, grand groupe même intitulé écarté
def test_preparer_sources_depuis_registre(conn, tmp_path):        # 1 talentsoft suivie, 1 générique proposée, 1 WTTJ suivie → [SourceTalentsoft], non_prises contient WTTJ, proposée ignorée
def test_plists_horaires_et_decouverte(tmp_path)
def test_decouvrir_sans_cle_code_1(...)
```

- [ ] **Step 2–4:** FAIL → implémenter → PASS ; suite complète verte.
- [ ] **Step 5:** `git commit -am "feat: scan depuis le registre, découverte en CLI et launchd"`

---

### Task 8: Page « Entreprises », fraîcheur, profil et liste des grands groupes

**Files:**
- Modify: `src/candidatures/web/app.py`, `web/templates/base.html`, `web/templates/liste.html`
- Create: `web/templates/entreprises.html`
- Modify: `config/grands_groupes.yaml`, `config/profil.exemple.yaml`, `README.md`
- Test: `tests/test_web.py`

**Interfaces:**
- Routes : `GET /entreprises` (sections « À valider », « Suivies », « En pause », « Refusées » repliée) ; `POST /entreprises/{id}/statut` (form `statut`, et `url_carrieres` facultatif : **obligatoire pour passer en `suivie` si l'entreprise n'en a pas** → sinon 400 avec message) ; `POST /entreprises` (ajout manuel : `nom`, `url_carrieres`, `categorie` défaut `pme`, statut `suivie`) ; redirections 303.
- Liste des offres : badge « nouvelle » si `date_detection` < 24 h ; paramètre `tri=date` (tri par `date_detection DESC`), défaut score.
- `grands_groupes.yaml` : les 19 entreprises du design ; pour chacune, l'implémenteur vérifie l'URL carrières en direct (curl) et renseigne `outil` quand c'est un flux (`talentsoft`, `successfactors`) ; sinon URL de la page carrières (lecteur générique). Confirmés : Voltalia `https://voltalia-career.talent-soft.com` (talentsoft), EDF `https://edfrecrute.edf.fr` (talentsoft), Engie `https://jobs.engie.com` (successfactors). TotalEnergies : portail Avature injoignable en direct le 2026-12-01 → page `https://careers.totalenergies.com` en générique, à vérifier. Entreprise sans URL vérifiable → retirée du fichier et listée dans le rapport de fin.
- Profil utilisateur (`config/profil.yaml`, non versionné) : `rayon_km: null` ; synonymes ajoutés au poste « photovoltaïque » : « chargé d'études », « chargé d'affaires », « ingénieur raccordement », « ingénieur études électriques », « ingénieur électricité », « ingénieur génie électrique » ; phrase ajoutée à `recherche` : « Mobile partout en France. » ; `profil.exemple.yaml` documente `rayon_km: null`.
- README : section V2 (Playwright, `decouvrir`, onglet Entreprises, horaires).
- [ ] **Step 1: Tests**

```python
def test_valider_sans_url_refuse(client_reg): r = client_reg.post("/entreprises/1/statut", data={"statut": "suivie"}); assert r.status_code == 400
def test_valider_avec_url(client_reg): ... statut suivie + url enregistrée
def test_refuser(client_reg)
def test_ajout_manuel(client_reg)
def test_page_entreprises_sections(client_reg): # raison de découverte affichée, dernier_resultat affiché
def test_badge_nouvelle_et_tri_date(client)
```

- [ ] **Step 2–4:** FAIL → implémenter → PASS ; suite complète verte.
- [ ] **Step 5:** `git add -A && git commit -m "feat: page Entreprises, fraîcheur et liste des grands groupes"`

---

### Task 9: Vérification réelle

- [ ] **Step 1:** `uv run playwright install chromium` (cache par défaut, hors projet).
- [ ] **Step 2:** `uv run pytest -q` → tout vert.
- [ ] **Step 3:** Scan réel sans clé Anthropic : `uv run candidatures scan` → les flux Talentsoft/SuccessFactors renvoient des offres (nombre > 0 affiché), les entreprises génériques affichent « Clé Anthropic absente », code 0.
- [ ] **Step 4:** Test manuel du navigateur : `uv run python -c` qui ouvre une page carrières générique de la liste via `navigateur_playwright()` et affiche la longueur du texte et le nombre de liens (> 0).
- [ ] **Step 5:** `git commit` des éventuels ajustements de `grands_groupes.yaml`.
