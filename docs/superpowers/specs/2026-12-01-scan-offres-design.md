# Assistant Candidatures — V1 : scan et tri des offres

*Design validé par conversation le 2026-12-01. Les points marqués **[choix Claude]** sont des décisions prises par Claude, non discutées avec l'utilisateur ; elles peuvent être corrigées.*

## 1. Intention

L'utilisateur cherche un emploi et veut une app personnelle qui **trouve les offres pour lui** et lui dit lesquelles valent le coup, au lieu de parcourir les sites à la main. À terme, l'app devra aussi **postuler** (scripts + IA). La V1 se concentre sur le scan et le tri, demandé explicitement comme priorité.

L'app est pour **une seule personne** (l'utilisateur). Une version multi-utilisateurs est envisagée plus tard mais explicitement repoussée.

## 2. Objectifs, non-objectifs, anti-objectifs

**Objectifs V1**
- Récupérer chaque jour, automatiquement, les nouvelles offres depuis plusieurs sources.
- Les mettre dans un format commun et supprimer les doublons (même offre sur plusieurs sources).
- Filtrer avec des règles simples et gratuites (métier, lieu, contrat, salaire, mots exclus).
- Faire noter par l'IA (Claude) les offres restantes, **avec une explication** : score 0–100, points forts, manques.
- Afficher le tout dans une page web locale, triée par score, avec des statuts.
- Envoyer un résumé quotidien des nouvelles offres pertinentes par email.

**Non-objectifs V1** (prévus plus tard, mais pas maintenant)
- Postuler automatiquement, générer CV ou lettres de motivation.
- Comptes utilisateurs, hébergement en ligne, multi-utilisateurs.
- Suivi des candidatures envoyées, lecture de Gmail, agenda d'entretiens.

**Anti-objectifs** (ce qui ferait de l'app un échec même si elle « marche ») **[choix Claude]**
- Faire bannir les comptes de l'utilisateur : pas de lecture automatisée de LinkedIn ou Indeed, qui l'interdisent.
- Rater silencieusement de bonnes offres parce que les filtres sont trop stricts : les offres écartées restent consultables, avec la raison du rejet.
- Une facture d'IA qui dérape : on note uniquement ce qui a passé les filtres, une seule fois par offre, avec un plafond quotidien.

## 3. Contraintes

- Tourne sur le **Mac de l'utilisateur** (macOS) ; le Mac n'est pas allumé en permanence.
- Le projet est dans un dossier **Synology Drive** (synchronisé). Une base SQLite dans un dossier synchronisé risque de se corrompre. **[choix Claude]** La base et les journaux vont donc dans `~/Library/Application Support/assistant-candidatures/` ; seuls le code et la configuration restent dans le projet.
- Clés API à créer par l'utilisateur : France Travail (portail francetravail.io), Adzuna (developer.adzuna.com), Anthropic. Elles sont stockées dans `.env`, jamais dans le code.
- Évolution possible plus tard : faire tourner l'app sur un NAS Synology (Docker) pour un fonctionnement 24h/24. Le code ne doit pas dépendre de macOS, sauf pour le lancement planifié.

## 4. Approches envisagées

| Approche | Avantages | Inconvénients |
|---|---|---|
| **A. Scripts Python locaux + base SQLite + page web locale + API Claude** | contrôle total, quasi gratuit, historique fiable, base pour la future candidature auto | il faut l'installer ; le Mac doit être allumé au moment du scan |
| B. Tâche programmée Claude Code sans code | prête en 10 minutes | résultats variables, pas d'historique ni de dédoublonnage fiable, plus chère, pas évolutive |
| C. Outil sans code (n8n / Make) | circuit visuel | trop limité pour la notation fine et la candidature auto ; payant si hébergé |

**Choix de l'utilisateur : A.**

## 5. Conception

### 5.1 Profil (`config/profil.yaml`)
Un fichier unique décrit l'utilisateur. Sa structure est pensée pour accepter plusieurs profils plus tard sans refonte **[choix Claude]**.
- Postes visés (intitulés + synonymes), mots-clés obligatoires et exclus
- Lieux (ville + rayon en km, télétravail accepté oui/non/partiel)
- Types de contrat (CDI, CDD, alternance, stage, freelance…)
- Salaire minimum (facultatif)
- Entreprises à surveiller (nom + URL de la page carrières) et entreprises exclues
- Chemin vers le CV (PDF ou texte) + un court texte libre « ce que je cherche », tous deux transmis à l'IA pour la notation

*Le contenu réel (poste, région, CV) sera fourni par l'utilisateur au moment de l'installation.*

### 5.2 Sources
Chaque source est un module indépendant qui renvoie des offres au format commun. Une source qui échoue ne bloque pas les autres.
1. **France Travail** — API officielle « Offres d'emploi v2 ».
2. **Adzuna** — API officielle (pays : France).
3. **Pages carrières des entreprises** hébergées sur un outil de recrutement qui publie une liste publique : Greenhouse, Lever, Ashby, Workable, SmartRecruiters. L'outil est détecté à partir de l'URL donnée dans le profil. Une entreprise hors de ces outils est signalée comme « non prise en charge » au lieu d'être ignorée en silence.
4. Hors V1 : Indeed, LinkedIn, Welcome to the Jungle, HelloWork, APEC (pas d'API, lecture automatisée interdite ou fragile).

### 5.3 Format commun d'une offre
id interne, source, id dans la source, URL, intitulé, entreprise, lieu (texte + coordonnées si dispo), contrat, salaire (min/max si dispo), télétravail, description complète, date de publication, date de première détection.

### 5.4 Dédoublonnage
- Même source + même id → même offre (mise à jour, pas de doublon).
- Entre sources : empreinte construite à partir de l'intitulé, de l'entreprise et de la ville normalisés (minuscules, sans accents ni ponctuation). Une offre en double est rattachée à la première ; toutes ses URLs sont conservées.

### 5.5 Tri en deux temps
1. **Filtres par règles** (gratuits) : **intitulé du poste**, contrat, distance ou télétravail, mots exclus, entreprises exclues, salaire minimum si connu. Une offre rejetée garde la raison du rejet.
   - **Filtre sur l'intitulé [choix Claude]** : il est indispensable pour les pages carrières, qui renvoient *toutes* les offres de l'entreprise. Une offre passe si son intitulé contient au moins un des postes visés ou un de leurs synonymes. La comparaison est volontairement **souple** : sans tenir compte des majuscules ni des accents, et par mots, pas par phrase exacte (« Développeur Python senior » correspond à « développeur python »). Pour France Travail et Adzuna, les postes visés servent aussi directement de requête de recherche dans l'API.
   - **Mots-clés obligatoires [choix Claude]** : ce n'est **pas** un rejet strict, pour ne pas rater de bonnes offres. Ils sont ajoutés à la requête de recherche des API quand c'est possible, et transmis à Claude, qui en tient compte dans le score.
   - Le risque de rater des offres est compensé par l'onglet « écartées » (§5.7), où l'on voit chaque rejet et sa raison, ce qui permet d'ajuster le profil.
2. **Notation par l'IA**, uniquement sur les offres qui ont passé les filtres et n'ont jamais été notées. Claude reçoit le profil, le CV et l'offre, et renvoie en JSON : `score` (0–100), `resume` (1 phrase), `points_forts[]`, `manques[]`. **[choix Claude]** Modèle par défaut : Claude Haiku 5.5 (le moins cher), modifiable dans la configuration ; plafond configurable du nombre de notations par jour (100 par défaut).

### 5.6 Lancement quotidien
Un `launchd` (agent macOS) lance le scan chaque jour à 8h. Si le Mac était en veille, le scan part au réveil. Il est aussi possible de le lancer à la main en ligne de commande. Chaque exécution est journalisée : nombre d'offres par source, erreurs, nouvelles offres, notations, coût estimé.

### 5.7 Page web locale
Accessible sur `http://localhost:<port fixe>` **[choix Claude : FastAPI + HTML rendu côté serveur, sans framework JS]**. **[choix Claude]** Le serveur est lancé automatiquement à l'ouverture de session par un second agent `launchd` (redémarrage automatique en cas d'arrêt) ; il est très léger. Elle contient :
- **Liste des offres** triée par score, avec filtres (statut, score minimum, source, date).
- **Fiche d'une offre** : description complète, explication de l'IA, liens vers l'annonce.
- **Statuts** : `nouvelle` → `intéressé` / `ignorée` / `postulé` (ce dernier sert à préparer la V2).
- Onglet « **écartées** » : offres rejetées par les filtres, avec la raison.
- Onglet « **dernier scan** » : santé de chaque source et entreprises non prises en charge.

### 5.8 Résumé par email
Après chaque scan, un email récapitule les nouvelles offres dont le score dépasse un seuil (70 par défaut), avec score, intitulé, entreprise, lieu, contrat, résumé de l'IA, points forts et manques. **[choix Claude]** L'email doit se suffire à lui-même, car il sera souvent lu sur téléphone, où `localhost` ne fonctionne pas : le lien principal pointe vers **l'annonce d'origine**, et le lien vers la page locale vient en second. Aucun email si rien de nouveau. **[choix Claude]** Envoi via SMTP Gmail avec un « mot de passe d'application » ; l'email est désactivable.

## 6. Laissé au constructeur
- Organisation du code, choix des bibliothèques (hors ce qui est fixé ci-dessus), gestionnaire de dépendances (uv recommandé).
- Schéma exact de la base, migrations.
- Prompt de notation (respecter le format de sortie du §5.5).
- Géocodage pour le calcul de distance (une solution gratuite suffit).
- Tests : tests automatiques sur les modules de sources (avec des réponses d'API enregistrées), sur le dédoublonnage, les filtres et le traitement de la réponse de l'IA.
- Commande d'installation qui crée le `launchd`, le dossier de données et un `.env` d'exemple, plus un README en français qui explique comment obtenir chaque clé API.
