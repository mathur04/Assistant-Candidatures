# Assistant Candidatures

Pour les apprenants du **Mastère Spécialisé Manageur Énergies Nouvelles** (ENSAM). Trois fois par jour, l'application va chercher les nouvelles offres d'emploi et de stage dans les énergies nouvelles : éolien, solaire, hydrogène, nucléaire, réseaux, stockage, smart grids, efficacité et management de l'énergie. Elle écarte celles qui ne vous correspondent pas, puis Claude note les autres de 0 à 100 en expliquant pourquoi. Vous retrouvez le tout sur une page web, sur votre ordinateur : **http://localhost:8765**.

Tout reste sur votre ordinateur : votre CV, votre profil et vos offres ne sont envoyés à personne, à part à Claude pour la notation.

## Ce qu'il vous faut

- Un **Mac** ou un **PC Windows** (10 ou 11), allumé de temps en temps.
- **Fortement conseillé : un abonnement Claude** (Pro ou Max, [claude.ai](https://claude.ai)). Claude note les offres et lit les pages carrières des entreprises. Sans abonnement, l'application marche quand même : les offres sont filtrées mais pas notées.
- Environ 15 minutes et une connexion internet.

## Installation

### Sur Mac

1. Ouvrez l'application **Terminal** (Cmd + Espace, tapez « Terminal », Entrée).
2. Collez cette ligne, puis appuyez sur Entrée :

   ```sh
   curl -fsSL https://raw.githubusercontent.com/mathur04/Assistant-Candidatures/main/install.sh | sh
   ```

### Sur Windows

1. Ouvrez **PowerShell** : clic droit sur le menu Démarrer, puis *Terminal* ou *Windows PowerShell*.
2. Collez cette ligne, puis appuyez sur Entrée :

   ```powershell
   irm https://raw.githubusercontent.com/mathur04/Assistant-Candidatures/main/install.ps1 | iex
   ```

### Ce que fait l'installation

Elle installe ce qu'il faut (Python, un navigateur invisible, Claude Code) dans le dossier `assistant-candidatures` de votre dossier personnel. Ensuite, elle vous pose une dizaine de questions :

- prénom, ville ;
- distance maximale (Entrée = toute la France) ;
- stage, CDI/CDD ou les deux, avec les dates du stage ;
- domaines qui vous intéressent, par ordre de priorité ;
- chemin de votre CV (vous pouvez glisser le fichier PDF dans la fenêtre) ;
- abonnement Claude ou non.

Elle programme enfin les scans automatiques et ouvre la page web.

### Connecter votre abonnement Claude (une seule fois)

Dans le même terminal, tapez `claude` puis Entrée. Dans Claude, tapez `/login`, puis suivez la connexion dans le navigateur. Une fois connecté, tapez `/exit`.

### Premier scan, sans attendre

```sh
cd ~/assistant-candidatures
uv run candidatures scan
```

Ensuite, ouvrez **http://localhost:8765** (pensez à l'ajouter à vos favoris).

## Au quotidien

- **Scans automatiques à 8h, 13h et 18h.** Si l'ordinateur est éteint ou en veille, le scan part dès qu'il se rallume.
- **Le lundi à 7h30**, Claude cherche des PME et startups de vos domaines. Validez-les dans l'onglet **Entreprises** : *Suivre* les ajoute aux scans, *Refuser* les écarte pour de bon.
- **Onglet Écartées** : les offres filtrées, avec la raison. C'est utile pour ajuster votre profil.

## Modifier votre profil

L'onglet **Profil** de la page web permet de tout changer sans terminal : ville et distance, stage ou CDI/CDD (avec les dates du stage), domaines, texte lu par Claude, mots qui écartent une offre, salaire minimum. Le bouton **Remplacer le CV** change votre CV (PDF ou texte).

**Profils enregistrés** : enregistrez le profil actuel sous un nom (« Stage été 2027 », « CDI »…), puis passez de l'un à l'autre avec **Utiliser**. La version précédente est toujours gardée dans `config/profil.avant-web.yaml`. Les changements s'appliquent dès le prochain scan.

## Suivre et préparer vos candidatures

- **Cliquez « Postulé »** sur une offre quand vous envoyez votre candidature. Elle apparaît dans l'onglet **Candidatures**, avec un rappel de relance une semaine plus tard. Le nombre de rappels du jour s'affiche à côté de l'onglet.
- **Sur la fiche de l'offre**, notez l'étape (relancée, entretien, offre reçue, refusée…), la date du prochain rappel, le contact et vos notes. L'historique garde chaque étape.
- **Une candidature faite ailleurs** (site d'une entreprise, salon…) s'ajoute en bas de l'onglet Candidatures.
- **« Préparer avec Claude »**, sur la fiche, rédige à la demande :
  - une lettre de motivation, un message court et les points du CV à mettre en avant ;
  - une préparation d'entretien : présentation, questions probables avec pistes de réponse, questions à poser ;
  - un courriel de relance.

  Claude s'appuie sur votre CV et l'annonce, n'invente rien et marque « [à compléter] » ce qu'il ne sait pas. Relisez toujours avant d'envoyer. Chaque rédaction prend 20 à 60 secondes et consomme du quota Claude.

## Commandes utiles

Ouvrez un terminal, puis `cd ~/assistant-candidatures` :

| Pour… | Tapez |
|---|---|
| Changer vos réponses (ville, domaines, stage, CV…) | onglet **Profil** de la page web, ou `uv run candidatures configurer` |
| Installer la dernière version (profil, CV et offres conservés) | `uv run candidatures mettre-a-jour` |
| Lancer un scan tout de suite | `uv run candidatures scan` |
| Chercher de nouvelles entreprises tout de suite | `uv run candidatures decouvrir` |
| Arrêter les scans automatiques et la page web | `uv run candidatures desinstaller` |
| Les remettre en route | `uv run candidatures installer` |

Relancer la commande d'installation sur un ordinateur où l'application est déjà installée fait simplement une mise à jour.

## Questions fréquentes

**Combien ça coûte ?** Rien de plus que votre abonnement Claude. Les notes consomment une partie de votre quota Claude, qui est partagé avec vos conversations. Si le quota est atteint, le scan continue sans notes et reprend au scan suivant (message « Quota Claude atteint »).

**Ça me trouve trop d'offres, ou pas assez.** Relancez `uv run candidatures configurer` et changez vos domaines ou la distance. Pour aller plus loin, éditez `config/profil.yaml` (chaque réglage est expliqué dans le fichier) :
- `postes` : mots cherchés dans l'intitulé des offres ;
- `mots_exclus` : mots qui écartent une offre ;
- `recherche` : ce que vous cherchez, en quelques phrases lues par Claude pour noter.

Attention : relancer `configurer` réécrit le texte `recherche`.

**Je ne cherche plus de stage.** Relancez `configurer` et choisissez « CDI/CDD » : les offres de stage seront écartées.

**Windows affiche une alerte du pare-feu.** Autorisez l'accès pour les *réseaux privés* : la page web n'est accessible que depuis votre ordinateur.

**« Claude Code n'est pas installé ».** Installez-le depuis [claude.com/claude-code](https://claude.com/claude-code), puis connectez-vous (voir plus haut). Sous Windows, Claude Code peut demander [Git pour Windows](https://git-scm.com/download/win) : installez-le avec les options par défaut.

**La page http://localhost:8765 ne s'ouvre pas.** Lancez `uv run candidatures installer` pour remettre la page en route. Ensuite, regardez les journaux :
- Mac : `~/Library/Application Support/assistant-candidatures/logs/` ;
- Windows : `%LOCALAPPDATA%\assistant-candidatures\logs\`.

**Sans abonnement Claude ?** Les offres sont filtrées mais pas notées. La lecture des pages carrières par Claude et la découverte d'entreprises sont désactivées. Une clé API Anthropic peut remplacer l'abonnement (choix 2 dans `configurer`), mais elle est payante à l'usage.

## Pour aller plus loin

### Sources

- **Grands groupes** (`config/grands_groupes.yaml`) : EDF (avec Enedis, EDF power solutions, Dalkia, Framatome… lus filiale par filiale), Engie, TotalEnergies, Voltalia, Neoen, Q ENERGY, Framatome, Vestas, RTE… Leurs offres passent par des flux (Talentsoft, SuccessFactors, Workable) ou sont lues sur leur page carrières par Claude.
- **PME et startups** découvertes chaque semaine, puis validées par vous.
- **Pages carrières de votre choix** (`entreprises_suivies` dans le profil, ou le formulaire de l'onglet Entreprises).
- **France Travail et Adzuna** (facultatif) : demandez des clés sur [francetravail.io](https://francetravail.io) (API « Offres d'emploi v2 ») et sur [developer.adzuna.com](https://developer.adzuna.com), puis renseignez-les dans `.env` (`FT_CLIENT_ID`, `FT_CLIENT_SECRET`, `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`).

### Réglages (`.env`)

| Variable | Rôle |
|---|---|
| `MOTEUR_IA` | `abonnement` (Claude Code), `api` (clé `ANTHROPIC_API_KEY`) ou `aucun` |
| `CLAUDE_BIN` | chemin de `claude` s'il n'est pas trouvé automatiquement |
| `MODELE_IA` | modèle de notation (`claude-haiku-5-5`) |
| `PLAFOND_NOTATIONS` / `PLAFOND_EXTRACTIONS` | notes / lectures de pages par jour (150 / 60) |
| `MODELE_DECOUVERTE` | modèle de la découverte (`claude-sonnet-5-5`) |
| `MODELE_PREPARATION` | modèle qui rédige lettres, préparations d'entretien et relances (`claude-sonnet-5-5`) |
| `EMAIL_ACTIF`, `SMTP_USER`, `SMTP_APP_PASSWORD`, `EMAIL_DEST`, `SEUIL_EMAIL` | email récapitulatif via Gmail (désactivé par défaut) |
| `PORT` | port de la page web (8765) |

### Données

La base et les journaux sont hors du dossier de l'application :
- Mac : `~/Library/Application Support/assistant-candidatures/` ;
- Windows : `%LOCALAPPDATA%\assistant-candidatures\`.

Sur Mac, si le dossier de l'application se trouve dans un dossier synchronisé (Drive, Synology…) et que `scan.launchd.log` affiche « Operation not permitted », donnez l'*Accès complet au disque* à `.venv/bin/python` dans *Réglages Système → Confidentialité et sécurité*.

### Pour contribuer

```sh
uv sync
uv run pytest
```

Le dépôt est `mathur04/Assistant-Candidatures`. Pour publier ailleurs, changez-le à quatre endroits : `DEPOT_GITHUB` dans `src/candidatures/mise_a_jour.py`, `REPO=` dans `install.sh`, `$Repo` dans `install.ps1`, et les deux commandes de ce README. Un test vérifie que les trois premiers concordent.
