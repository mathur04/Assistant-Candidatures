from pathlib import Path

import pytest

from candidatures.config import ProfilInvalide, charger_profil, charger_settings
from candidatures.modeles import Contrat


def test_profil_exemple_valide():
    from candidatures.config import DOMAINES
    p = charger_profil(Path("config/profil.exemple.yaml"))
    assert p.postes and p.lieu.rayon_km is None
    assert all(isinstance(c, Contrat) for c in p.contrats) and Contrat.STAGE in p.contrats
    assert {x.domaine for x in p.postes} == set(DOMAINES)  # chaque domaine de la formation est couvert
    assert "stage" not in p.mots_exclus and "stagiaire" not in p.mots_exclus
    assert p.stage is not None and p.stage.debut == "2027-04" and p.stage.duree_mois == 6


def test_profil_sans_poste_refuse(tmp_path):
    f = tmp_path / "p.yaml"
    f.write_text("postes: []\nlieu: {ville: Lyon, code_postal: '69001'}\ncontrats: [CDI]\ncv: cv.pdf\n")
    with pytest.raises(ProfilInvalide):
        charger_profil(f)


def test_profil_absent_refuse(tmp_path):
    with pytest.raises(ProfilInvalide):
        charger_profil(tmp_path / "absent.yaml")


def test_settings_defauts(tmp_path, monkeypatch):
    for v in ["MODELE_IA", "PLAFOND_NOTATIONS", "SEUIL_EMAIL", "PORT"]:
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "d"))
    s = charger_settings(env_file=None)
    assert s.modele_ia == "claude-haiku-5-5" and s.plafond_notations == 150
    assert s.seuil_email == 70 and s.port == 8765
    assert (tmp_path / "d").is_dir()


def test_settings_lit_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "d"))
    monkeypatch.setenv("PLAFOND_NOTATIONS", "5")
    monkeypatch.setenv("EMAIL_ACTIF", "false")
    s = charger_settings(env_file=None)
    assert s.plafond_notations == 5 and s.email_actif is False


def test_rayon_none_et_nouveaux_reglages(tmp_path, monkeypatch):
    from candidatures.config import Lieu
    assert Lieu(ville="Melun", code_postal="77000", rayon_km=None).rayon_km is None
    for v in ["PLAFOND_NOTATIONS", "PLAFOND_EXTRACTIONS", "MODELE_DECOUVERTE"]:
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    s = charger_settings(env_file=None)
    assert s.plafond_notations == 150 and s.plafond_extractions == 60 and s.modele_decouverte == "claude-sonnet-5-5"


def test_moteur_ia(tmp_path, monkeypatch):
    from pydantic import ValidationError
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("MOTEUR_IA", raising=False)
    assert charger_settings(env_file=None).moteur_ia == "api"
    monkeypatch.setenv("MOTEUR_IA", "abonnement")
    monkeypatch.setenv("CLAUDE_BIN", "/opt/claude")
    s = charger_settings(env_file=None)
    assert s.moteur_ia == "abonnement" and s.claude_bin == "/opt/claude"
    monkeypatch.setenv("MOTEUR_IA", "autre")
    with pytest.raises(ValidationError):
        charger_settings(env_file=None)


def test_dossier_donnees_windows():
    from candidatures.config import dossier_donnees
    assert dossier_donnees("win32", {"LOCALAPPDATA": "C:/L"}) == Path("C:/L") / "assistant-candidatures"


def test_dossier_donnees_mac():
    from candidatures.config import dossier_donnees
    assert dossier_donnees("darwin", {}) == Path.home() / "Library" / "Application Support" / "assistant-candidatures"


@pytest.mark.parametrize("debut", ["2027-13", "avril", "2027-4"])
def test_stage_format(debut):
    from pydantic import ValidationError

    from candidatures.config import Stage
    with pytest.raises(ValidationError):
        Stage(debut=debut, duree_mois=6)


def test_stage_duree_bornee():
    from pydantic import ValidationError

    from candidatures.config import Stage
    with pytest.raises(ValidationError):
        Stage(debut="2027-04", duree_mois=13)
