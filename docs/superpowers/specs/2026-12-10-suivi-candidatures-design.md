# Suivi et préparation des candidatures — conception courte

## Pourquoi
L'app trouve et note les offres, mais s'arrête au statut « Postulé ». L'auteur veut aussi suivre ses
candidatures (où en est chacune, quand relancer) et se faire aider pour les préparer. Il a laissé tous les
choix au constructeur (« fais tout toi-même ») : ce qui suit est donc le choix du constructeur.

## Ce qui est construit
1. **Suivi** (sur l'offre, pas de table à part) : `etape` (envoyée, relancée, entretien, offre reçue, refusée,
   abandonnée), `postule_le`, `rappel_le` (prochaine action), `contact`, `notes`, et un **journal** daté
   (table `evenements`) qui garde chaque changement d'étape et chaque note.
   - Passer une offre en « Postulé » ouvre le suivi : étape « envoyée », date du jour, rappel à J+7.
   - Passer en « relancée » repousse le rappel à J+7 ; une étape finale (offre, refus, abandon) efface le rappel.
2. **Page « Candidatures »** (nouvel onglet, avec le nombre de rappels échus) : « À faire » (rappels échus
   ou du jour), « En cours », « Terminées » ; et un formulaire pour **ajouter une candidature faite hors de
   l'app** (entreprise, intitulé, lien, lieu, contrat).
3. **Préparation par Claude, à la demande** (bouton sur la fiche, jamais automatique : chaque génération
   consomme du quota) :
   - « Préparer ma candidature » : lettre de motivation, message court d'accompagnement, éléments du CV à
     mettre en avant, mots-clés de l'offre à reprendre ;
   - « Préparer l'entretien » : présentation d'une minute, questions probables avec pistes de réponse tirées
     du CV, points faibles à préparer, questions à poser ;
   - « Rédiger une relance » : courriel court.
   Le texte est gardé en base (table `preparations`), régénérable, avec un bouton « Copier ».
   Claude n'invente aucune expérience absente du CV ; ce qui manque est marqué « [à compléter] ».
   Modèle : `MODELE_PREPARATION` (par défaut `claude-sonnet-5-5`), via l'abonnement ou la clé API ;
   en mode `aucun`, les boutons expliquent qu'il faut Claude.

## Non-objectifs
- Pas de lecture de la boîte mail, pas d'envoi automatique, pas de notifications système.
- Pas de calendrier d'entretiens : la date de rappel sert de « prochaine action ».

## Approches
| Approche | Pour | Contre | Choix |
|---|---|---|---|
| Suivi sur l'offre + journal | une seule fiche par candidature, réutilise la page existante | colonnes en plus sur `offres` | **retenue** |
| Table `candidatures` séparée | modèle « pur » | doublonne entreprise/intitulé, jointures partout | écartée |
| Préparation générée automatiquement au passage en « Postulé » | zéro clic | consomme du quota même quand inutile | écartée |
