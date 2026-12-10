import pytest

from candidatures.enrichissement import contrat_depuis_texte, enrichir, lieu_depuis_texte, salaire_depuis_texte
from candidatures.modeles import Contrat, Offre


@pytest.mark.parametrize("intitule, attendu", [
    ("Stagiaire Ingénieur Exploitation & Maintenance Hydrogène (H/F)", Contrat.STAGE),
    ("Stage Développement de projets EnR", Contrat.STAGE),
    ("Stage - Chargé d'affaires Gestion d'Actifs - Eolien Nord F/H", Contrat.STAGE),
    ("Internship - Grid engineer", Contrat.STAGE),
    ("Engineering Intern", Contrat.STAGE),
    ("Chargé de Mission CEE F/H en CDD Non-Cadre", Contrat.CDD),
    ("Technicien d'exploitation Réseau de chaleur Le Mans H/F (CDD) F/H", Contrat.CDD),
    ("Ingénieur électricité - CDI", Contrat.CDI),
    ("Alternance - Ingénieur réseaux", Contrat.ALTERNANCE),
    ("Apprenti(e) technicien", Contrat.ALTERNANCE),
    ("Technicien intérim maintenance", Contrat.INTERIM),
    ("International Project Manager", None),
    ("Internal auditor", None),
    ("Ingénieur spécialiste HTA H/F", None),
])
def test_contrat_depuis_intitule(intitule, attendu):
    assert contrat_depuis_texte(intitule, "") == attendu


def test_contrat_depuis_champ_description():
    desc = "Famille professionnelle : X\n\n Type de contrat : CDD\n\n Description du poste : ..."
    assert contrat_depuis_texte("Chargé de conception raccordement F/H", desc) == Contrat.CDD
    assert contrat_depuis_texte("Ingénieur", "Contrat : Stage de 6 mois") == Contrat.STAGE
    assert contrat_depuis_texte("Ingénieur", "Type de contrat : Contrat à durée indéterminée") == Contrat.CDI


def test_mention_libre_de_cdi_ignoree():
    desc = "Une prime de 1500€ si vous recommandez un candidat qui est embauché en CDI."
    assert contrat_depuis_texte("Automaticien (F/H)", desc) is None


def test_intitule_prime_sur_description():
    assert contrat_depuis_texte("Stage ingénieur", "Type de contrat : CDI") == Contrat.STAGE


@pytest.mark.parametrize("desc, attendu", [
    ("blabla\n\n Ville : Cruas, Meysse", "Cruas, Meysse"),
    ("Localisation : Lyon (69)\nAutre : x", "Lyon (69)"),
    ("Lieu de travail : Paris La Défense", "Paris La Défense"),
    ("Lieu : Nantes.", "Nantes"),
    ("Aucune indication ici", None),
    ("Ville : " + "x" * 200, None),
])
def test_lieu_depuis_description(desc, attendu):
    assert lieu_depuis_texte(desc) == attendu


@pytest.mark.parametrize("desc, attendu", [
    ("une rémunération comprise entre 27K€ et 33K€ vous sera proposée", (27000, 33000)),
    ("Salaire : 35 000 € - 40 000 € brut annuel", (35000, 40000)),
    ("Rémunération : de 38 à 45 k€ selon profil", (38000, 45000)),
    ("Rémunération : 45 k€ brut annuel", (45000, 45000)),
    ("Salaire : 42000 euros", (42000, 42000)),
    ("Gratification : 1 300 € / mois", None),
    ("Rémunération : 2 500 € brut mensuel", None),
    ("Prime de cooptation de 1500€", None),
    ("Pas de salaire", None),
])
def test_salaire_depuis_description(desc, attendu):
    assert salaire_depuis_texte(desc) == attendu


def _offre(**kw):
    base = dict(source="s", source_id="1", url="https://x", intitule="Ingénieur", description="")
    return Offre(**(base | kw))


def test_enrichir_complete_sans_ecraser():
    o = _offre(intitule="Stage Développement EnR", contrat=Contrat.CDI, lieu="Paris",
               description="Ville : Lyon\nentre 27K€ et 33K€")
    e = enrichir(o)
    assert e.contrat == Contrat.STAGE and e.lieu == "Paris" and (e.salaire_min, e.salaire_max) == (27000, 33000)
    assert o.contrat == Contrat.CDI  # l'original n'est pas modifié


def test_enrichir_remplit_lieu_et_garde_salaire_source():
    e = enrichir(_offre(description="Type de contrat : CDI\n Ville : Grenoble\n 30K€", salaire_min=50000))
    assert e.contrat == Contrat.CDI and e.lieu == "Grenoble" and e.salaire_min == 50000 and e.salaire_max is None
