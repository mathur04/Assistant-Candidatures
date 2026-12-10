# Partage avec la promo « Manageur Énergies Nouvelles » — conception

## Pourquoi
L'auteur veut partager l'Assistant Candidatures avec les autres apprenants du Mastère Spécialisé
Manageur Énergies Nouvelles (ENSAM Lille). Chacun l'utilise **seul, sur son ordinateur**, avec son CV,
sa ville et son abonnement Claude. La recherche doit couvrir **tous les domaines de la formation**,
et plus seulement le photovoltaïque et l'électronique, et elle doit aussi inclure les **stages** (la
mission entreprise dure 4 à 6 mois, d'avril à octobre).

## Objectifs
1. **Profil « énergies nouvelles » par défaut**, construit sur les modules de la maquette :
   - B1 : éolien et hydrolien, solaire thermique et photovoltaïque, hydrogène, nucléaire, sources carbonées ;
   - B2 : réseaux de transport et de distribution, stockage et services système, réseaux intelligents ;
   - B3 : contrôle dynamique et flexibilité, systèmes multi-énergies, efficacité énergétique et management de l'énergie.
2. **Stages** : chacun choisit ce qu'il cherche (stage, CDI/CDD, ou les deux).
3. **Mac et Windows** : installation, tâches automatiques (scans à 8h, 13h et 18h, découverte le lundi à 7h30) et page web permanente sur les deux systèmes.
4. **Installation en une commande** pour un débutant, puis **un assistant de configuration**.
5. **Mises à jour en une commande**, sans toucher au profil, au CV, au `.env` ni à la base.
6. **Code partageable** : aucune donnée personnelle de l'auteur dans les fichiers suivis.

## Non-objectifs
- Pas de liste d'offres commune, pas de serveur partagé.
- Pas d'application « double-clic » (.app / .exe).
- Linux n'est pas pris en charge officiellement (ça devrait marcher, mais ce n'est pas testé).

## Anti-objectifs
Ce qui serait un échec même si tout fonctionne techniquement :
- un camarade bloqué à l'installation sans message compréhensible ;
- une mise à jour qui écrase son profil, son CV ou ses offres ;
- le nom, l'email ou le CV de l'auteur visibles par les autres ;
- une fenêtre de terminal qui reste ouverte en permanence sous Windows.

## Approches envisagées
| Approche | Avantages | Inconvénients | Choix |
|---|---|---|---|
| **A. Dépôt GitHub + commande d'installation** | Mises à jour faciles, une seule source de vérité | l'auteur a besoin d'un compte GitHub | **Retenue par l'auteur** |
| B. Zip partagé (Drive, Teams…) | Pas de GitHub | Chaque correction impose de renvoyer un zip et de réinstaller | Écartée |
| C. Application double-clic | Le plus confortable à l'usage | Lourde pour deux systèmes (Chromium), alertes de sécurité des applis non signées | Écartée |

## Décisions de l'auteur
- Usage individuel ; stages inclus ; Mac et Windows ; approche A.
- **Son propre profil est élargi** lui aussi : il garde le PV en priorité dans son texte de recherche, mais les postes couvrent tous les domaines de la formation, et STAGE fait partie des contrats.

## Conception

### 1. Profil par défaut et filtres
- **`config/profil.exemple.yaml`** devient le profil « énergies nouvelles » :
  - des `postes` par domaine, avec des synonymes FR/EN (exemples : chef de projet éolien, ingénieur hydrogène, ingénieur réseaux électriques, ingénieur stockage / BESS, smart grid, energy manager, ingénieur efficacité énergétique, chargé d'affaires énergie, ingénieur sûreté / nucléaire, chargé d'études photovoltaïque, ingénieur génie électrique…) ;
  - un texte `recherche` neutre, que l'assistant remplace.
- **Mots exclus par défaut** : « alternance », « alternant », « apprenti », « apprentissage ». « stage » et « stagiaire » ne sont exclus que si l'utilisateur ne cherche pas de stage (l'assistant gère ça).
- **Nouveau champ facultatif du profil** : `stage: {debut: "2027-04", duree_mois: 6}`.
  - Il est transmis à la notation, avec la consigne de juger aussi la compatibilité des dates et de la durée pour une offre de stage.
  - Sans ce champ, rien ne change.
- **`config/grands_groupes.yaml`** s'élargit à quelques acteurs des autres domaines (réseaux, éolien, hydrogène, nucléaire, efficacité énergétique), par exemple RTE, Enedis, Vestas, Siemens Gamesa, Air Liquide, Framatome, Schneider Electric, Dalkia. Ne sont gardés que ceux dont la page carrières se lit vraiment (lecture vérifiée en réel), comme pour la V2.

### 2. Multiplateforme
- **Dossier de données** :
  - macOS : inchangé (`~/Library/Application Support/assistant-candidatures`) ;
  - Windows : `%LOCALAPPDATA%\assistant-candidatures`.
- **`installer` / `desinstaller`** choisissent le planificateur selon le système :
  - macOS : launchd, inchangé ;
  - Windows : Planificateur de tâches, via `schtasks` ou un XML importé. On y retrouve les scans à 8h, 13h et 18h (rattrapés au réveil de l'ordinateur quand c'est possible), la découverte du lundi à 7h30 et la page web lancée à l'ouverture de session.
  - Sous Windows, aucune fenêtre de console visible : la tâche lance `pythonw` ou un équivalent sans fenêtre.
- **Exécutable et binaire `claude`** :
  - exécutable : `.venv/bin/candidatures` sur macOS, `.venv\Scripts\candidatures.exe` sur Windows ;
  - recherche de `claude` : `shutil.which`, puis `~/.local/bin/claude(.exe)`.
- Tous les tests de l'installeur s'exécutent sur n'importe quel système : génération des tâches vérifiée sans les installer.

### 3. Installation et mise à jour
- **Deux scripts à la racine** du dépôt : `install.sh` (macOS) et `install.ps1` (Windows). Ils sont lancés par `curl -fsSL <url> | sh` sur Mac et `irm <url> | iex` sur Windows. Chacun, dans l'ordre :
  1. installe uv s'il manque (installeur officiel) ;
  2. télécharge l'archive zip de la branche `main` depuis GitHub dans `~/assistant-candidatures` (**pas besoin de git**) ;
  3. lance `uv sync`, puis `uv run playwright install chromium` ;
  4. installe Claude Code s'il manque (installeur officiel) et explique comment se connecter (`claude`, puis `/login`) ;
  5. lance `candidatures configurer`, puis `candidatures installer` ;
  6. à chaque étape, affiche un message clair en cas d'échec.
- **`candidatures mettre-a-jour`** télécharge la dernière archive et remplace le code, sans toucher à :
  - `config/profil.yaml`, `config/cv.*`, `.env` ;
  - la base, qui est de toute façon hors du dossier.
  Il relance ensuite `uv sync`, puis réinstalle les tâches.

### 4. Assistant `candidatures configurer`
Il pose ses questions dans le terminal, en français, avec des valeurs par défaut et la possibilité de le relancer :
- prénom ;
- ville et code postal ;
- zone de recherche : rayon en km ou France entière ;
- ce qu'il cherche : stage, CDI/CDD ou les deux ; pour un stage, mois de début et durée (par défaut avril, 6 mois) ;
- domaines prioritaires, dans la liste de la formation ;
- chemin du CV, copié vers `config/cv.<ext>` ;
- moteur IA : abonnement (recommandé), clé API ou aucun.

Il écrit ensuite `config/profil.yaml`, à partir du profil par défaut filtré sur les domaines choisis, avec le texte `recherche` rédigé à partir des réponses. Il écrit aussi `.env`, avec l'email désactivé.

### 5. Mode sans Claude (`MOTEUR_IA=aucun`)
C'est mon choix, faute de savoir si tout le monde a un abonnement :
- filtres par règles uniquement, offres non notées ;
- sources génériques (pages lues par Claude) : « Non disponible sans Claude » ;
- découverte désactivée, avec un message.

La page web affiche les offres non notées.

### 6. Code partageable
- **README réécrit pour des débutants** : prérequis, la commande d'installation pour chaque système, connexion à Claude, usage quotidien, mise à jour, désinstallation, FAQ.
- **Données personnelles retirées des fichiers suivis** :
  - `pyproject.toml` (auteur), `tests/test_config.py`, `tests/test_flux.py` (ville personnelle → une ville neutre) ;
  - `docs/superpowers/plans/2026-12-01-sources-directes.md`.
- **Historique git.** Les commits portent le nom et l'email de l'auteur. Il décide au moment de publier : publier l'historique tel quel, ou une copie neuve en un seul commit.
- **Publication sur GitHub.** C'est l'auteur qui crée le dépôt et choisit public ou privé ; on ne pousse qu'avec son accord.
- **Tant que le dépôt n'existe pas**, l'URL de téléchargement reste une constante unique (`DEPOT_GITHUB`) à renseigner.

## Contrainte de vérification
La partie Windows ne peut pas être essayée en réel ici, car le développement se fait sur un Mac. Elle est couverte par des tests automatiques, mais un premier camarade sous Windows devra faire l'installation réelle et faire remonter les problèmes.

## Laissé au constructeur
- Format exact des tâches Windows (`schtasks` ou XML).
- Liste finale des grands groupes ajoutés, selon ce qui se lit réellement.
- Formulation des questions de l'assistant.
- Bibliothèque éventuelle pour le dossier de données (`platformdirs` acceptable).
