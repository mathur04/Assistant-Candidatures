from candidatures.modeles import Offre
from candidatures.normalisation import empreinte, extraire_ville, normaliser, tokens


def test_normaliser():
    assert normaliser("Développeur·se Python (H/F) – Senior!") == "developpeur se python senior"


def test_normaliser_retire_variantes_genre():
    assert normaliser("Comptable F/H") == "comptable"
    assert normaliser("Dev M/F") == "dev"


def test_tokens():
    assert tokens("Développeur Python H/F") == {"developpeur", "python"}


def test_extraire_ville():
    assert extraire_ville("69 - Lyon") == "lyon"
    assert extraire_ville("Lyon, Rhône") == "lyon"
    assert extraire_ville("Lyon 3e Arrondissement") == "lyon"
    assert extraire_ville("Saint-Étienne (42)") == "saint etienne"
    assert extraire_ville(None) == ""


def test_empreinte_identique_entre_sources():
    a = Offre("france_travail", "1", "u", "Développeur Python H/F", "d", entreprise="ACME", lieu="69 - Lyon")
    b = Offre("adzuna", "2", "v", "developpeur python", "d", entreprise="Acme", lieu="Lyon, Rhône")
    assert empreinte(a) == empreinte(b) is not None


def test_empreinte_differe_si_ville_differe():
    a = Offre("a", "1", "u", "Dev", "d", entreprise="ACME", lieu="Lyon")
    b = Offre("b", "2", "u", "Dev", "d", entreprise="ACME", lieu="Paris")
    assert empreinte(a) != empreinte(b)


def test_pas_empreinte_sans_entreprise():
    assert empreinte(Offre("france_travail", "1", "u", "Dev", "d", entreprise=None, lieu="Lyon")) is None


def test_pas_empreinte_sans_ville():
    assert empreinte(Offre("x", "1", "u", "Dev", "d", entreprise="ACME", lieu=None)) is None
