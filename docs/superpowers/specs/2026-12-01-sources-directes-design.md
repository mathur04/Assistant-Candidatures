# Assistant Candidatures — V2 : scan direct des sites d'entreprises

*Design issu de la conversation du 2026-12-01. S'appuie sur la V1 (`2026-12-01-scan-offres-design.md`), déjà construite et fusionnée. Les points marqués **[choix Claude]** sont des décisions de Claude, non discutées avec l'utilisateur.*

## 1. Intention

L'utilisateur (ingénieur électronique junior, qui vise en priorité le photovoltaïque et les renouvelables, et en second choix l'électronique embarquée) veut **les offres le plus tôt possible après leur publication**. Il préfère pour cela aller chercher les offres **directement sur les sites des entreprises** plutôt que de passer par les agrégateurs (France Travail, Adzuna).

Deux circuits :
1. **Grands groupes** : une liste fixe, proposée par Claude puis ajustée par l'utilisateur.
2. **Startups, PME, petits groupes** : l'app **les découvre elle-même**, dans toute la France.

L'utilisateur est **prêt à déménager** : l'éloignement ne doit plus écarter une offre.

## 2. Objectifs, non-objectifs, anti-objectifs

**Objectifs**
- Lire les offres des grands groupes directement depuis leur outil de recrutement, filtrées sur les postes du profil.
- Lire les offres de n'importe quel site carrières de PME ou startup grâce à un lecteur générique s'appuyant sur Claude.
- Découvrir chaque semaine de nouvelles entreprises pertinentes dans toute la France, à faire valider par l'utilisateur.
- Scanner plusieurs fois par jour.
- Gérer les entreprises depuis la page web locale.

**Non-objectifs**
- Email ou alerte (décision explicite : « pas de mail » pour le moment). L'email V1 reste désactivé (`EMAIL_ACTIF=false`).
- Candidature automatique.
- Réactiver France Travail et Adzuna : ils restent dans le code, inactifs sans clé.

**Anti-objectifs**
- Une liste d'entreprises polluée par des cabinets de recrutement, des agrégateurs ou des entreprises hors sujet. D'où la validation humaine des entreprises découvertes.
- Une facture d'IA qui gonfle avec la fréquence de scan. Claude ne relit une page que si son contenu a changé ; la découverte d'entreprises est plafonnée.
- Lire des sites qui interdisent les robots ou dont les conditions l'interdisent (Indeed, LinkedIn, Welcome to the Jungle, HelloWork, APEC), comme en V1. Une entreprise dont la seule page carrières est sur l'un de ces sites est marquée « non prise en charge ».
- Charger les serveurs des entreprises : une requête à la fois par site, avec un délai entre deux requêtes et un User-Agent honnête.

## 3. Contraintes

- La V1 existe : base SQLite, filtres, notation par Claude Haiku 5.5, page web FastAPI, launchd. On l'étend, on ne la réécrit pas.
- macOS, Mac pas toujours allumé ; le projet est dans un dossier Synology Drive.
- Un navigateur invisible (Playwright + Chromium, environ 150 Mo) est accepté, à installer dans le cache de Playwright, **hors du dossier synchronisé**.

## 4. Approches envisagées

| Approche | Avantages | Inconvénients |
|---|---|---|
| **A. Lecteurs spécialisés par outil (grands groupes) + lecture générique par Claude (PME) + découverte hebdomadaire par Claude** | fiable sur les gros volumes, peu coûteux grâce à la détection de changement, couvre n'importe quel site | plus de code (un module par outil) ; navigateur invisible à installer |
| B. Claude lit toutes les pages, grands groupes compris | moins de code | ingérable pour des centaines d'offres paginées et filtrées ; offres oubliées |
| C. Claude pilote un navigateur sur chaque site | s'adapte à tout | lent et cher, incompatible avec un scan toutes les 2 à 3 h |

**Choix de l'utilisateur : A.**

## 5. Conception

### 5.1 Registre des entreprises
Une nouvelle table `entreprises` dans la base. Champs :
- `nom`
- `site`
- `url_carrieres`
- `categorie` : `grand_groupe` ou `pme`
- `outil` : détecté automatiquement (voir §5.2), ou `generique`, ou `non_pris_en_charge`
- `statut` : `proposee`, `suivie`, `refusee` ou `en_pause`
- `origine` : `liste`, `decouverte` ou `manuelle`
- `raison_decouverte` : une phrase donnée par Claude
- `dernier_scan`, `dernier_resultat` (nombre d'offres ou erreur), `empreinte_page`

**Grands groupes [choix Claude]** : la liste initiale est dans un fichier versionné `config/grands_groupes.yaml` (nom + URL carrières), synchronisé dans la table au démarrage du scan avec le statut `suivie`. Liste proposée, à ajuster par l'utilisateur :
- TotalEnergies (Avature)
- Engie (SuccessFactors)
- EDF / EDF Renouvelables (Talentsoft)
- Voltalia (Talentsoft)
- Neoen
- Urbasolar
- GreenYellow
- Reden
- Tenergie
- Photosol
- Q ENERGY France
- Technique Solaire
- Amarenco
- CVE
- JPee
- Valorem
- BayWa r.e. France
- RWE Renouvelables France
- Iberdrola France

Le constructeur vérifie l'URL carrières et l'outil de chacun. Les entreprises sans URL fiable sont retirées de la liste et signalées.

**Priorité entre le fichier et la base [choix Claude]** : le fichier sert à *ajouter* des grands groupes. Une entreprise du fichier absente de la base y est créée avec le statut `suivie`. Une entreprise déjà présente garde le statut choisi dans la page web (pause, refus). Une entreprise retirée du fichier reste en base, inchangée.

Le champ `entreprises_suivies` du profil V1 reste lu : ses entrées sont importées avec l'origine `manuelle`.

### 5.2 Lecteurs spécialisés (grands groupes)
Chaque lecteur interroge l'outil de l'entreprise en **filtrant sur les postes du profil** quand l'outil le permet ; sinon, il récupère la liste complète et applique le filtre d'intitulé de la V1 avant toute autre requête.

Lecteurs :
- les 5 lecteurs de la V1 (Greenhouse, Lever, Ashby, Workable, SmartRecruiters) ;
- les nouveaux lecteurs, en ne gardant que ceux utilisés par au moins une entreprise de la liste : **Talentsoft / Cegid**, **SAP SuccessFactors**, **Avature**, **Workday**, **Teamtailor**.

L'outil est détecté à partir de l'URL carrières, comme en V1. Si aucun lecteur ne convient, l'entreprise passe au lecteur générique.

Les modules suivent le contrat `Source` de la V1 et renvoient des `Offre`, avec description complète si possible. Si un outil ne fournit la description que sur la page de l'offre, on ne la récupère que pour les offres dont l'intitulé passe le filtre (même logique que SmartRecruiters en V1).

### 5.3 Lecteur générique (PME, startups, secours)
1. **Téléchargement** de la page carrières avec httpx. Si le texte visible est quasi vide ou si la page dépend manifestement de JavaScript, nouvel essai avec **Playwright (Chromium invisible)**.
2. **Détection de changement** : empreinte du texte visible normalisé. Si elle est identique au dernier scan, on s'arrête là : **aucun appel à l'IA**.
3. **Extraction** : si la page a changé, Claude Haiku 5.5 reçoit le texte visible et la liste des liens de la page. Il renvoie en sortie structurée la liste des offres présentes, chacune avec intitulé, URL absolue, lieu et contrat si visibles. Il signale aussi si la page ne contient **aucune liste d'offres** (mauvaise URL) ; dans ce cas, l'entreprise est signalée dans la page « Entreprises ».
4. **Détail** : pour chaque offre **nouvelle** dont l'intitulé passe le filtre, on télécharge la page de l'offre et son texte visible devient la description, sans IA.
5. **Garde-fous** : texte envoyé à Claude tronqué à une taille maximale (raisonnable pour une page carrières, laissée au constructeur) ; au plus 3 pages de liste suivies par entreprise (pagination) ; une URL d'offre extraite qui n'existe pas dans les liens de la page est ignorée (protection contre les offres inventées).

### 5.4 Découverte d'entreprises (hebdomadaire)
- Commande `candidatures decouvrir`, lancée par launchd chaque lundi à 7h.
- Claude, **avec l'outil de recherche web**, cherche des entreprises françaises (startups, PME, ETI) du photovoltaïque, de l'autoconsommation, des renouvelables, du stockage et des bureaux d'études électriques, qui recrutent des ingénieurs ou des chargés d'études. La recherche couvre toute la France et s'appuie sur le profil (postes, texte « ce que je cherche »).
- Claude renvoie en sortie structurée, pour chaque entreprise : nom, site, URL de la page carrières si trouvée, ville, taille estimée, et une phrase expliquant pourquoi elle est pertinente.
- **Exclusions** : entreprises déjà connues (tous statuts confondus, y compris refusées), cabinets de recrutement, agences d'intérim et agrégateurs. Les noms déjà connus sont envoyés à Claude pour qu'il ne les repropose pas, et un contrôle par nom normalisé et domaine est refait à la réception.
- Les entreprises trouvées entrent avec le statut `proposee`. **Aucune n'est scannée avant validation.**
- **Entreprise sans URL carrières [choix Claude]** : le bouton **Suivre** est remplacé par un champ « URL de la page carrières » suivi du bouton **Suivre** ; l'entreprise ne peut pas être suivie sans URL.
- **[choix Claude]** Modèle : Claude Sonnet 5.5 (la recherche web demande plus de jugement que la notation). Plafond : 20 recherches web par exécution et 30 entreprises proposées au maximum. Coût estimé : de l'ordre de 0,50 $ par semaine.

### 5.5 Fréquence de scan
**[choix Claude]** Le scan des offres est lancé par launchd à **7h, 10h, 13h, 16h et 19h**, et un scan manuel reste possible. Le plafond quotidien de notations (100) reste valable ; il sera peut-être à relever selon le volume observé.

### 5.6 Filtres et notation
- **Filtre d'intitulé selon la catégorie [choix Claude]** : dans le secteur, beaucoup de postes pertinents ne contiennent aucun mot du profil (« Chargé d'études électriques », « Ingénieur raccordement », « Chargé d'affaires »).
  - **PME et startups suivies** : l'entreprise a été choisie parce qu'elle est dans le secteur, et ses volumes sont faibles. Le filtre d'intitulé ne s'applique pas ; seuls les mots exclus, le contrat et le pays filtrent, puis Claude note.
  - **Grands groupes** : les volumes sont élevés (des centaines d'offres, tous métiers). Le filtre d'intitulé s'applique. Le profil est élargi avec des intitulés du secteur : « chargé d'études », « chargé d'affaires », « ingénieur raccordement », « ingénieur études électriques », « ingénieur électricité », « ingénieur génie électrique ».
- **Pays [choix Claude]** : la mobilité porte sur **la France**. Une offre dont le lieu est clairement hors de France est écartée avec la raison « Hors de France ». Un lieu inconnu passe (même règle que la V1). Quand l'outil le permet, la recherche est filtrée sur la France dès la requête.
- **Ordre et plafonds [choix Claude]** : la notation traite les offres **les plus récentes d'abord** (déjà le cas en V1). Le plafond de notations passe à **150 par jour**. L'extraction par Claude du lecteur générique a son propre plafond de **60 appels par jour**. Au-delà, l'entreprise est sautée sans mettre à jour son empreinte, et elle sera relue au scan suivant. Pour éviter les faux changements, l'empreinte de page ne porte que sur le texte des liens et des titres, sans dates ni compteurs.
- **Lieu** : le rayon devient facultatif (`rayon_km: null` = aucune limite). Le profil de l'utilisateur passe à `null`. Le lieu de l'offre est transmis à Claude, et le texte « ce que je cherche » précise que l'utilisateur est mobile partout en France.
- Les autres filtres et la notation sont inchangés.

### 5.7 Page web
Nouvel onglet **« Entreprises »** :
- section « À valider » : entreprises proposées, avec leur raison de découverte et des boutons **Suivre** / **Refuser** ;
- section « Suivies » : catégorie, outil détecté, dernier scan et dernier résultat (nombre d'offres ou erreur), et un bouton **Mettre en pause** ;
- un formulaire pour **ajouter une entreprise à la main** (nom + URL carrières).

Liste des offres : un badge **« nouvelle »** sur les offres détectées depuis moins de 24 h, et un tri possible par date de détection **[choix Claude]**, pour servir l'objectif de fraîcheur.

## 6. Laissé au constructeur
- Endpoints exacts de chaque outil de recrutement, à vérifier sur les vraies entreprises de la liste ; les réponses réelles sont enregistrées comme fixtures de test.
- Heuristique « page dépendante de JavaScript », délai entre requêtes, taille maximale du texte.
- Prompts d'extraction et de découverte (sorties structurées imposées en §5.3 et §5.4).
- Migration de la base existante (ajout de tables et de colonnes sans perte de données).
- Mise à jour du README : installation de Playwright, commande `decouvrir`, onglet Entreprises.
