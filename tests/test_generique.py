from datetime import date
from pathlib import Path
from types import SimpleNamespace

import anthropic
import httpx
import pytest

from candidatures.config import Lieu, Poste, Profil
from candidatures.db import incrementer_compteur, lire_compteur
from candidatures.modeles import Contrat
from candidatures.pages import Page, empreinte_page
from candidatures.registre import Categorie, StatutEntreprise, ajouter_entreprise, obtenir_entreprise
from candidatures.sources.generique import (
    ExtractionImpossible, ExtractionPage, OffreExtraite, PlafondAtteint, SourceGenerique, extraire,
)

LISTE = Page("https://pme.fr/jobs", "Nos offres\nIngénieur PV\nChargé d'études",
             [("Ingénieur PV", "https://pme.fr/jobs/1"), ("Chargé d'études", "https://pme.fr/jobs/2"),
              ("Page 2", "https://pme.fr/jobs?p=2")], ["Nos offres"])


@pytest.fixture
def profil():
    return Profil(postes=[Poste(intitule="pv")], lieu=Lieu(ville="D", code_postal="1", rayon_km=None),
                  contrats=[Contrat.CDI], cv=Path("c"))


class Tele:
    def __init__(self, pages=None):
        self.pages = pages or {}
        self.demandes = []

    def page(self, url):
        self.demandes.append(url)
        if url in self.pages:
            return self.pages[url]
        if url.startswith("https://pme.fr/jobs/"):
            return Page(url, f"Description de {url}", [], [])
        return LISTE


class Extracteur:
    def __init__(self, resultats):
        self.resultats, self.appels = list(resultats), 0

    def __call__(self, page):
        self.appels += 1
        r = self.resultats.pop(0) if len(self.resultats) > 1 else self.resultats[0]
        return r, 0.001


def ent(conn, empreinte=None):
    i = ajouter_entreprise(conn, "PME Solaire", "https://pme.fr/jobs", Categorie.PME, StatutEntreprise.SUIVIE, "manuelle")
    if empreinte:
        conn.execute("UPDATE entreprises SET empreinte_page=? WHERE id=?", (empreinte, i))
        conn.commit()
    return obtenir_entreprise(conn, i)


DEUX = ExtractionPage(contient_offres=True, offres=[
    OffreExtraite(intitule="Ingénieur PV", url="https://pme.fr/jobs/1", lieu="Lyon", contrat="CDI"),
    OffreExtraite(intitule="Offre inventée", url="https://pme.fr/jobs/999", lieu=None, contrat=None)], page_suivante=None)


def src(conn, e, extr, tele=None, plafond=60):
    return SourceGenerique(e, conn, tele or Tele(), extr, plafond)


def test_page_inchangee_aucun_appel_ia(conn, profil):
    e = ent(conn, empreinte_page(LISTE))
    x = Extracteur([DEUX])
    assert src(conn, e, x).recuperer(profil) == [] and x.appels == 0
    assert obtenir_entreprise(conn, e["id"])["dernier_resultat"] == "Inchangée"


def test_url_inventee_ignoree_et_description(conn, profil):
    e = ent(conn)
    s = src(conn, e, Extracteur([DEUX]))
    (o,) = s.recuperer(profil)
    assert o.url == "https://pme.fr/jobs/1" and o.source == "ent:PME Solaire" and o.entreprise == "PME Solaire"
    assert o.description == "Description de https://pme.fr/jobs/1" and o.contrat == Contrat.CDI and o.lieu == "Lyon"
    assert s.cout_usd == pytest.approx(0.001)
    r = obtenir_entreprise(conn, e["id"])
    assert r["empreinte_page"] == empreinte_page(LISTE) and r["dernier_resultat"] == "1 offre(s)"
    assert lire_compteur(conn, "extractions", date.today()) == 1


def test_plafond_atteint_empreinte_non_mise_a_jour(conn, profil):
    e = ent(conn, "ancienne")
    incrementer_compteur(conn, "extractions", date.today())
    with pytest.raises(PlafondAtteint):
        src(conn, e, Extracteur([DEUX]), plafond=1).recuperer(profil)
    assert obtenir_entreprise(conn, e["id"])["empreinte_page"] == "ancienne"


def test_page_sans_offres_signalee(conn, profil):
    e = ent(conn)
    assert src(conn, e, Extracteur([ExtractionPage(contient_offres=False, offres=[], page_suivante=None)])).recuperer(profil) == []
    assert "URL à vérifier" in obtenir_entreprise(conn, e["id"])["dernier_resultat"]


def test_pagination_limitee_a_3(conn, profil):
    e = ent(conn)
    suite = ExtractionPage(contient_offres=True, offres=[], page_suivante="https://pme.fr/jobs?p=2")
    x = Extracteur([suite])
    src(conn, e, x).recuperer(profil)
    assert x.appels == 3


def test_page_suivante_inventee_ignoree(conn, profil):
    e = ent(conn)
    x = Extracteur([ExtractionPage(contient_offres=True, offres=[], page_suivante="https://ailleurs.fr/p2")])
    src(conn, e, x).recuperer(profil)
    assert x.appels == 1


def test_offre_deja_connue_ignoree(conn, profil):
    from candidatures.db import debut_execution, enregistrer_offre
    from candidatures.modeles import Offre
    e = ent(conn)
    enregistrer_offre(conn, Offre("ent:PME Solaire", "https://pme.fr/jobs/1", "https://pme.fr/jobs/1", "Ingénieur PV", "d"),
                      None, debut_execution(conn))
    t = Tele()
    assert src(conn, e, Extracteur([DEUX]), tele=t).recuperer(profil) == []
    assert "https://pme.fr/jobs/1" not in t.demandes


def test_extraire_erreur_api():
    class C:
        messages = SimpleNamespace(parse=lambda **k: (_ for _ in ()).throw(
            anthropic.APIConnectionError(request=httpx.Request("POST", "https://x"))))
    with pytest.raises(ExtractionImpossible):
        extraire(C(), "claude-haiku-5-5", LISTE)


def test_extraire_appel():
    appels = []

    def parse(**k):
        appels.append(k)
        return SimpleNamespace(stop_reason="end_turn", parsed_output=DEUX,
                               usage=SimpleNamespace(input_tokens=1000, output_tokens=100, cache_read_input_tokens=0,
                                                     cache_creation_input_tokens=0))
    r, cout = extraire(SimpleNamespace(messages=SimpleNamespace(parse=parse)), "claude-haiku-5-5", LISTE)
    assert r is DEUX and cout > 0 and appels[0]["output_format"] is ExtractionPage
    contenu = appels[0]["messages"][0]["content"]
    assert "https://pme.fr/jobs/2" in contenu and "Chargé d'études" in contenu


def test_extraction_echouee_comptee_dans_le_plafond(conn, profil):
    def echec(page):
        raise ExtractionImpossible("tronquée")
    with pytest.raises(ExtractionImpossible):
        src(conn, ent(conn), echec).recuperer(profil)
    assert lire_compteur(conn, "extractions", date.today()) == 1


def test_extraire_max_tokens_suffisant():
    appels = []

    def parse(**k):
        appels.append(k)
        return SimpleNamespace(stop_reason="end_turn", parsed_output=DEUX,
                               usage=SimpleNamespace(input_tokens=1, output_tokens=1, cache_read_input_tokens=0,
                                                     cache_creation_input_tokens=0))
    extraire(SimpleNamespace(messages=SimpleNamespace(parse=parse)), "claude-haiku-5-5", LISTE)
    assert appels[0]["max_tokens"] >= 16000


def test_extraire_claude_code():
    from candidatures.sources.generique import extraire_claude_code
    appels = []

    def faux(invite, systeme, schema, modele, **kw):
        appels.append((invite, systeme, schema, modele))
        return DEUX, 0.002
    r, cout = extraire_claude_code("claude-haiku-5-5", LISTE, appeler=faux)
    invite, systeme, schema, modele = appels[0]
    assert r is DEUX and cout == 0.002 and schema is ExtractionPage and modele == "claude-haiku-5-5"
    assert "https://pme.fr/jobs/2" in invite and "jamais inventée" in systeme


def test_extraire_claude_code_erreurs():
    from candidatures.claude_code import ClaudeCodeIndisponible, QuotaAtteint
    from candidatures.sources.generique import extraire_claude_code

    def lever(e):
        def f(*a, **k):
            raise e
        return f
    with pytest.raises(ExtractionImpossible):
        extraire_claude_code("m", LISTE, appeler=lever(ClaudeCodeIndisponible("non connecté")))
    with pytest.raises(QuotaAtteint):
        extraire_claude_code("m", LISTE, appeler=lever(QuotaAtteint("quota")))
