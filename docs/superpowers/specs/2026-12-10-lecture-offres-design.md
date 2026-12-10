# Lecture des offres et interface — conception courte

## Pourquoi
Sur 115 offres retenues, 92 ont un contrat « INCONNU » et aucune offre EDF/Framatome n'a de lieu, alors que
l'annonce les donne (« Type de contrat : CDD », « Ville : Grenoble ») ou que l'intitulé les dit (« Stagiaire… »,
« …en CDD »). La page (un grand tableau) est peu lisible. L'auteur veut une page plus claire pour lui et la promo,
avec le lieu, le contrat **et le salaire** bien visibles.

## Objectifs
1. **Lire contrat, lieu, salaire là où ils sont écrits**, par des règles (gratuites, testées) :
   - contrat : l'intitulé d'abord (stage/stagiaire/intern, alternance/apprenti, CDD, CDI, intérim) — il **prime**
     sur le contrat de la source (« Stage … » classé CDI chez Akuo) ; sinon les champs de la description
     (« Type de contrat : … », « Contrat : … ») ;
   - lieu : champs de la description (« Ville : », « Localisation : », « Lieu de travail : », « Lieu : ») ;
   - salaire annuel : « entre 27K€ et 33K€ », « 35 000 € - 40 000 € », « 45 k€ » (15 k€–250 k€, jamais un montant
     mensuel).
   Appliqué avant les filtres (un stage détecté chez quelqu'un qui ne cherche pas de stage est écarté) et
   rattrapé sur les offres déjà en base au début de chaque scan.
2. **Claude complète le reste** pendant la notation : champs facultatifs `contrat`, `lieu`, `salaire` (texte
   court, ex. « 1 300 €/mois ») quand l'offre les donne quelque part ; affichés si les règles n'ont rien trouvé.
3. **Liste en cartes** : score, intitulé, puces contrat / lieu / salaire / entreprise, « il y a 2 j », résumé
   Claude, boutons de statut directement sur la carte. Filtres en boutons : contrat (Tous, Stage, CDI, CDD),
   statut, recherche par mot, tri. Les offres de même intitulé et même entreprise sont regroupées (« aussi à … »).
4. **Fiche aérée** : puces, points forts / manques en listes, description en paragraphes.

## Non-objectifs
- Pas de lecture des pages détaillées des offres (trop de requêtes).
- Pas de lieu déduit de l'intitulé (trop d'erreurs : « Eolien Nord », « PACA ») : Claude s'en charge.

## Approches
| Approche | Pour | Contre | Choix |
|---|---|---|---|
| Règles + Claude en complément | gratuit et fiable là où c'est écrit, Claude couvre le reste sans appel en plus | deux sources à fusionner à l'affichage | **retenue** |
| Tout par Claude | une seule logique | les filtres passent avant la notation ; offres non notées sans info | écartée |
| Règles seules | simple | Engie/Vestas resteraient sans contrat | écartée |

L'auteur a validé la proposition et ajouté le salaire.
