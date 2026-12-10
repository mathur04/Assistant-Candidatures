from pathlib import Path
from types import SimpleNamespace

import pytest

from candidatures.config import Lieu, Poste, Profil, Settings
from candidatures.decouverte import EntrepriseTrouvee, ResultatDecouverte, decouvrir, rechercher
from candidatures.modeles import Contrat
from candidatures.registre import Categorie, StatutEntreprise, ajouter_entreprise, lister_entreprises

U = SimpleNamespace(input_tokens=1000, output_tokens=500, cache_read_input_tokens=0, cache_creation_input_tokens=0,
                    server_tool_use=SimpleNamespace(web_search_requests=3))


def reponse(stop, texte="Liste : Sun'R, Ilek"):
    return SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="text", text=texte)], usage=U)


class Client:
    def __init__(self, reponses, resultat=None):
        self.reponses, self.appels_beta, self.appels_parse = list(reponses), [], []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))
        self.messages = SimpleNamespace(parse=self._parse)
        self.resultat = resultat

    def _create(self, **k):
        self.appels_beta.append(k)
        return self.reponses.pop(0) if len(self.reponses) > 1 else self.reponses[0]

    def _parse(self, **k):
        self.appels_parse.append(k)
        return SimpleNamespace(stop_reason="end_turn", parsed_output=self.resultat, usage=U)


@pytest.fixture
def profil():
    return Profil(postes=[Poste(intitule="photovoltaïque")], lieu=Lieu(ville="D", code_postal="1", rayon_km=None),
                  contrats=[Contrat.CDI], cv=Path("c"), recherche="PV en priorité")


def E(nom, site=None, url=None):
    return EntrepriseTrouvee(nom=nom, site=site, url_carrieres=url, ville="Lyon", taille="PME", raison="Installateur PV")


def test_fallbacks_et_outil_web(profil):
    c = Client([reponse("end_turn")])
    texte, cout = rechercher(c, "claude-sonnet-5-5", profil, ["Engie"])
    k = c.appels_beta[0]
    assert k["model"] == "claude-sonnet-5-5" and k["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in k["betas"]
    (outil,) = k["tools"]
    assert outil["type"] == "web_search_20260209" and outil["max_uses"] == 20
    assert "Engie" in k["messages"][0]["content"] and "PV en priorité" in k["messages"][0]["content"]
    assert texte == "Liste : Sun'R, Ilek" and cout == pytest.approx((1000 * 2 + 500 * 10) / 1e6 + 3 * 0.01)


def test_pause_turn_reprend(profil):
    c = Client([reponse("pause_turn", "début"), reponse("end_turn", "fin")])
    texte, _ = rechercher(c, "claude-sonnet-5-5", profil, [])
    assert len(c.appels_beta) == 2
    msgs = c.appels_beta[1]["messages"]
    assert msgs[-1]["role"] == "assistant" and len(msgs) == 2
    assert texte == "fin"


def test_pause_turn_limite(profil):
    c = Client([reponse("pause_turn", "partiel")])
    texte, _ = rechercher(c, "claude-sonnet-5-5", profil, [])
    assert len(c.appels_beta) == 6 and texte == "partiel"


def test_refusee_non_reproposee(conn, profil, tmp_path):
    ajouter_entreprise(conn, "Sun'R", None, Categorie.PME, StatutEntreprise.REFUSEE, "decouverte", site="https://sunr.fr")
    res = ResultatDecouverte(entreprises=[E("SUNR"), E("Sun R Énergie", site="https://www.sunr.fr"), E("Ilek", url="https://ilek.fr/jobs")])
    c = Client([reponse("end_turn")], res)
    ids = decouvrir(conn, c, Settings(data_dir=tmp_path), profil)
    assert len(ids) == 1
    noms = {e["nom"]: e["statut"] for e in lister_entreprises(conn)}
    assert noms == {"Sun'R": "refusee", "Ilek": "proposee"}
    assert "Sun'R" in c.appels_beta[0]["messages"][0]["content"]


def test_limite_30(conn, profil, tmp_path):
    res = ResultatDecouverte(entreprises=[E(f"Entreprise {i}") for i in range(40)])
    assert len(decouvrir(conn, Client([reponse("end_turn")], res), Settings(data_dir=tmp_path), profil)) == 30


def test_entreprise_decouverte_categorie_pme_et_raison(conn, profil, tmp_path):
    decouvrir(conn, Client([reponse("end_turn")], ResultatDecouverte(entreprises=[E("Ilek", url="https://ilek.fr/jobs")])),
              Settings(data_dir=tmp_path), profil)
    (e,) = lister_entreprises(conn)
    assert (e["categorie"], e["origine"], e["raison_decouverte"], e["url_carrieres"]) == ("pme", "decouverte", "Installateur PV", "https://ilek.fr/jobs")


def test_decouvrir_abonnement(conn, profil, tmp_path):
    appels = []

    def faux(invite, systeme, schema, modele, **kw):
        appels.append((invite, schema, modele, kw))
        return ResultatDecouverte(entreprises=[E("Ilek", url="https://ilek.fr/jobs")]), 0.4
    s = Settings(data_dir=tmp_path, moteur_ia="abonnement")
    ids = decouvrir(conn, None, s, profil, appeler=faux)
    assert len(ids) == 1 and lister_entreprises(conn)[0]["statut"] == "proposee"
    invite, schema, modele, kw = appels[0]
    assert schema is ResultatDecouverte and modele == "claude-sonnet-5-5"
    assert kw["outils"] == ("WebSearch",) and kw["delai"] == 900 and "photovoltaïque" in invite
