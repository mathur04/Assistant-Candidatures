# Lecture des offres et interface — plan

> Exécution inline (superpowers:executing-plans), TDD à chaque tâche.

**Goal:** contrat, lieu et salaire lus et affichés ; liste en cartes lisible.
**Spec:** docs/superpowers/specs/2026-12-10-lecture-offres-design.md
**Tech:** Python 3.13, FastAPI + Jinja2, SQLite (json_extract), pytest.

## Global Constraints
- Interface en français ; aucune dépendance nouvelle ; pas de JS obligatoire (formulaires GET/POST).
- L'intitulé prime pour le contrat ; aucun montant mensuel en salaire annuel ; salaire retenu entre 15 000 et 250 000.

## Review Focus
- « International », « internal » ne doivent pas donner STAGE ; « Tuteur… » sans « stage » non plus.
- « embauché en CDI » dans un texte de cooptation ne doit pas donner CDI (seuls les champs étiquetés comptent).
- « 1 300 € / mois » ne doit pas devenir un salaire annuel.
- Une offre retenue dont le contrat redevient ALTERNANCE (non recherché) après rattrapage est écartée.
- Ancienne notation_json sans les nouveaux champs : la page s'affiche.

### Task 1: `enrichissement.py`
- Create `src/candidatures/enrichissement.py`, test `tests/test_enrichissement.py`.
- `contrat_depuis_texte(intitule: str, description: str) -> Contrat | None`
- `lieu_depuis_texte(description: str) -> str | None`
- `salaire_depuis_texte(description: str) -> tuple[int, int] | None`
- `enrichir(offre: Offre) -> Offre` (copie ; intitulé prime ; ne remplace jamais un lieu/salaire déjà fourni).
- Cas : « Stagiaire Ingénieur… » → STAGE ; « Akuo Stage … » avec contrat CDI → STAGE ; « … en CDD Non-Cadre » → CDD ;
  « Type de contrat : CDD » → CDD ; « Ville : Cruas, Meysse » → « Cruas, Meysse » ; « entre 27K€ et 33K€ » → (27000, 33000) ;
  « 45 k€ brut annuel » → (45000, 45000) ; « 1 300 € / mois » → None ; Review Focus 1–3.

### Task 2: scan — enrichir avant enregistrement, rattraper la base
- `scan._traiter_offre` appelle `enrichir(offre)` avant `enregistrer_offre`.
- `db.rattraper_enrichissement(conn, contrats_voulus: list[Contrat]) -> int` : relit intitulé/description des offres
  (contrat INCONNU, lieu ou salaire vides, ou intitulé qui contredit le contrat), met à jour, écarte celles dont le
  contrat n'est plus recherché (raison « Contrat X non recherché »). Appelée en début de `executer_scan`.
- Tests dans `tests/test_scan.py` / `tests/test_db.py`.

### Task 3: notation — champs facultatifs
- `Notation` et `NoteOffre` : `contrat: str | None = None`, `lieu: str | None = None`, `salaire: str | None = None`.
- Consigne système : remplir ces champs seulement si l'offre les donne (intitulé ou texte), sinon null.
- `noter_lot_claude_code` recopie ces champs. Tests dans `tests/test_notation.py`.

### Task 4: page web
- `db.lister_offres(..., contrat: str | None, recherche: str | None)` (contrat : colonne ou `json_extract(notation_json,'$.contrat')`).
- `web/presentation.py` : `regrouper(offres) -> list[Carte]` (même intitulé normalisé + entreprise), `infos(o) -> dict`
  (contrat, lieu, salaire affichables, règles d'abord puis Claude), filtre `il_y_a`.
- Templates : cartes, puces, filtres-boutons, statut sur la carte ; fiche aérée. Tests `tests/test_web.py`, `tests/test_presentation.py`.
