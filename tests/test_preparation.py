import json
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from candidatures.claude_code import ClaudeCodeIndisponible, QuotaAtteint
from candidatures.config import Lieu, Poste, Profil, Settings, Stage
from candidatures.db import enregistrer_notation, enregistrer_offre, marquer_filtre, obtenir_offre
from candidatures.modeles import Notation
from candidatures.preparation import (PreparationImpossible, Texte, TypePreparation, construire_invite, generateur,
                                      obtenir_preparations, preparer)
from candidatures.suivi import mettre_a_jour_suivi, ouvrir_suivi

PROFIL = Profil(postes=[Poste(intitule="photovoltaïque")], lieu=Lieu(ville="Paris", code_postal="75001"),
                contrats=["CDI", "STAGE"], cv=Path("cv"), prenom="Alex", recherche="Un poste dans le solaire.",
                stage=Stage(debut="2027-04", duree_mois=6))


@pytest.fixture
def id_offre(conn, offre):
    i, _ = enregistrer_offre(conn, replace(offre, intitule="Ingénieur PV", description="Dimensionnement de centrales"),
                             None, 1)
    marquer_filtre(conn, i, [])
    enregistrer_notation(conn, i, Notation(score=70, resume="r", points_forts=["PV"], manques=["Anglais courant"]), 0)
    return i


class FauxGenerer:
    def __init__(self, texte="Madame, Monsieur…", exception=None):
        self.texte, self.exception, self.appels = texte, exception, []

    def __call__(self, invite, systeme):
        self.appels.append((invite, systeme))
        if self.exception:
            raise self.exception
        return Texte(texte=self.texte), 0.02


def test_invite_candidature(conn, id_offre):
    systeme, invite = construire_invite(TypePreparation.CANDIDATURE, obtenir_offre(conn, id_offre), PROFIL, "CV D'ALEX")
    assert "CV D'ALEX" in systeme and "Alex" in systeme and "Un poste dans le solaire." in systeme
    assert "avril 2027" in systeme  # stage recherché
    assert "[à compléter]" in systeme and "N'invente" in systeme
    assert "Ingénieur PV" in invite and "Dimensionnement de centrales" in invite and "Anglais courant" in invite
    assert "lettre de motivation" in invite.lower()


def test_invite_entretien_et_relance(conn, id_offre):
    ouvrir_suivi(conn, id_offre, date(2026, 12, 1))
    mettre_a_jour_suivi(conn, id_offre, None, "Mme Durand", "Entretien RH passé")
    o = obtenir_offre(conn, id_offre)
    _, entretien = construire_invite(TypePreparation.ENTRETIEN, o, PROFIL, "cv")
    assert "questions" in entretien.lower() and "Entretien RH passé" in entretien
    _, relance = construire_invite(TypePreparation.RELANCE, o, PROFIL, "cv")
    assert "relance" in relance.lower() and "01/12/2026" in relance and "Mme Durand" in relance


def test_preparer_enregistre_et_remplace(conn, id_offre):
    assert preparer(conn, id_offre, TypePreparation.CANDIDATURE, PROFIL, "cv", FauxGenerer("v1")) == "v1"
    preparer(conn, id_offre, TypePreparation.CANDIDATURE, PROFIL, "cv", FauxGenerer("v2"))
    preparer(conn, id_offre, TypePreparation.RELANCE, PROFIL, "cv", FauxGenerer("relance"))
    p = obtenir_preparations(conn, id_offre)
    assert p["candidature"]["texte"] == "v2" and p["relance"]["texte"] == "relance" and "entretien" not in p


@pytest.mark.parametrize("erreur, message", [
    (QuotaAtteint("You've hit your limit"), "Quota Claude atteint"),
    (ClaudeCodeIndisponible("Not logged in · Please run /login"), "/login"),
])
def test_preparer_erreurs_claires(conn, id_offre, erreur, message):
    with pytest.raises(PreparationImpossible, match=message):
        preparer(conn, id_offre, TypePreparation.ENTRETIEN, PROFIL, "cv", FauxGenerer(exception=erreur))
    assert obtenir_preparations(conn, id_offre) == {}


def test_preparer_texte_vide_refuse(conn, id_offre):
    with pytest.raises(PreparationImpossible):
        preparer(conn, id_offre, TypePreparation.ENTRETIEN, PROFIL, "cv", FauxGenerer("   "))


def test_generateur_selon_moteur(tmp_path):
    assert generateur(Settings(data_dir=tmp_path, moteur_ia="aucun")) is None
    assert generateur(Settings(data_dir=tmp_path, moteur_ia="api", anthropic_api_key=None)) is None
    assert callable(generateur(Settings(data_dir=tmp_path, moteur_ia="abonnement")))
    assert Settings(data_dir=tmp_path).modele_preparation == "claude-sonnet-5-5"


def test_generateur_abonnement_appelle_claude_code(tmp_path, monkeypatch):
    appels = []

    def faux_appeler(invite, systeme, schema, modele, **kw):
        appels.append((schema, modele, kw.get("delai")))
        return Texte(texte="ok"), 0.01
    monkeypatch.setattr("candidatures.claude_code.appeler", faux_appeler)
    g = generateur(Settings(data_dir=tmp_path, moteur_ia="abonnement"))
    assert g("invite", "systeme") == (Texte(texte="ok"), 0.01)
    assert appels == [(Texte, "claude-sonnet-5-5", 300)]
