from pathlib import Path

import pytest
import yaml

from candidatures.assistant import (Reponses, commande_configurer, construire_profil, ecrire_env, poser_questions,
                                    reponses_depuis_profil)
from candidatures.config import DOMAINES, Profil, Stage
from candidatures.modeles import Contrat

RACINE = Path(__file__).parent.parent
EXEMPLE = yaml.safe_load((RACINE / "config" / "profil.exemple.yaml").read_text(encoding="utf-8"))


def rep(**kw):
    base = dict(prenom="Léa", ville="Lille", code_postal="59000", rayon_km=None,
                contrats=[Contrat.CDI, Contrat.CDD, Contrat.STAGE], stage=Stage(debut="2027-04", duree_mois=6),
                domaines=["reseaux", "hydrogene"], cv_source=None, moteur="abonnement", cle_api=None)
    return Reponses(**{**base, **kw})


def test_profil_filtre_par_domaine():
    d = construire_profil(rep(), EXEMPLE, None)
    assert {p["domaine"] for p in d["postes"]} == {"reseaux", "hydrogene"}
    assert "Réseaux électriques" in d["recherche"] and "Hydrogène" in d["recherche"] and "Léa" in d["recherche"]
    assert d["recherche"].index("Réseaux") < d["recherche"].index("Hydrogène")  # ordre = priorité
    assert d["stage"] == {"debut": "2027-04", "duree_mois": 6} and d["prenom"] == "Léa"


def test_stage_non_demande_exclut_stage():
    d = construire_profil(rep(contrats=[Contrat.CDI, Contrat.CDD], stage=None), EXEMPLE, None)
    assert "stage" in d["mots_exclus"] and "stagiaire" in d["mots_exclus"]
    assert d.get("stage") is None and "STAGE" not in d["contrats"]


def test_profil_genere_valide():
    p = Profil(**construire_profil(rep(cv_source=Path("/x/mon cv.pdf")), EXEMPLE, None))
    assert p.cv == Path("config/cv.pdf") and p.lieu.ville == "Lille" and p.lieu.rayon_km is None


def test_reprise_ancien_profil():
    ancien = {**EXEMPLE, "entreprises_suivies": [{"nom": "A", "url": "https://a.fr"}],
              "entreprises_exclues": ["B"], "salaire_min": 38000, "cv": "config/cv.txt"}
    d = construire_profil(rep(), EXEMPLE, ancien)
    assert d["entreprises_suivies"] == [{"nom": "A", "url": "https://a.fr"}]
    assert d["entreprises_exclues"] == ["B"] and d["salaire_min"] == 38000 and d["cv"] == "config/cv.txt"


def test_reponses_depuis_profil_aller_retour():
    d = construire_profil(rep(), EXEMPLE, None)
    r = reponses_depuis_profil(d, {"MOTEUR_IA": "abonnement"})
    assert r.prenom == "Léa" and r.domaines == ["reseaux", "hydrogene"] and r.stage == Stage(debut="2027-04", duree_mois=6)
    assert r.moteur == "abonnement" and r.cv_source is None


def test_ecrire_env_conserve_autres_lignes(tmp_path):
    f = tmp_path / ".env"
    f.write_text("PORT=9000\nMOTEUR_IA=api\n# commentaire\nEMAIL_ACTIF=true\n")
    ecrire_env(f, rep(moteur="api", cle_api="sk-test"))
    lignes = f.read_text().splitlines()
    assert "PORT=9000" in lignes and "# commentaire" in lignes and "MOTEUR_IA=api" in lignes
    assert "ANTHROPIC_API_KEY=sk-test" in lignes and "EMAIL_ACTIF=false" in lignes
    assert sum(l.startswith("MOTEUR_IA=") for l in lignes) == 1


class Clavier:
    def __init__(self, *reponses):
        self.reponses, self.questions = list(reponses), []

    def __call__(self, question=""):
        self.questions.append(question)
        if not self.reponses:
            raise EOFError
        return self.reponses.pop(0)


def test_questions_reponses_invalides_reposees(tmp_path):
    cv = tmp_path / "CV Léa.pdf"
    cv.write_bytes(b"%PDF")
    clavier = Clavier("Léa", "Lille", "59000", "abc", "50", "9", "3", "2027-4", "2027-04", "", "2, 5",
                      f"'{cv}'", "1")
    r = poser_questions(clavier, lambda *a: None)
    assert r.rayon_km == 50 and r.contrats == [Contrat.CDI, Contrat.CDD, Contrat.STAGE]
    assert r.stage == Stage(debut="2027-04", duree_mois=6) and r.domaines == ["solaire", "reseaux"]
    assert r.cv_source == cv and r.moteur == "abonnement"


def test_questions_defauts_entree():
    defauts = rep()
    r = poser_questions(Clavier(*[""] * 12), lambda *a: None, defauts=defauts, cv_existant=True)
    assert r == defauts


def test_questions_entree_coupee_abandonne():
    from candidatures.assistant import ConfigurationAbandonnee
    with pytest.raises(ConfigurationAbandonnee):
        poser_questions(Clavier(), lambda *a: None)


def test_commande_configurer_bout_en_bout(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "profil.exemple.yaml").write_text((RACINE / "config" / "profil.exemple.yaml").read_text())
    (tmp_path / ".env.exemple").write_text("PORT=8765\nMOTEUR_IA=api\n")
    cv = tmp_path / "cv.txt"
    cv.write_text("Mon CV")
    sortie = []
    clavier = Clavier("Léa", "Lille", "59000", "", "1", "", "", "", str(cv), "3")
    assert commande_configurer(tmp_path, clavier, sortie.append) == 0
    p = Profil(**yaml.safe_load((tmp_path / "config" / "profil.yaml").read_text(encoding="utf-8")))
    assert p.contrats == [Contrat.STAGE] and {x.domaine for x in p.postes} == set(DOMAINES)
    assert (tmp_path / "config" / "cv.txt").read_text() == "Mon CV"
    env = (tmp_path / ".env").read_text()
    assert "MOTEUR_IA=aucun" in env and "PORT=8765" in env
    assert any("candidatures installer" in s for s in sortie)
