import io
import re
import subprocess
import zipfile
from pathlib import Path

import httpx
import pytest

from candidatures.mise_a_jour import (DEPOT_GITHUB, MiseAJourImpossible, appliquer_archive, commande_mettre_a_jour,
                                      url_archive)

RACINE = Path(__file__).parent.parent


def archive(fichiers: dict[str, str], racine="assistant-candidatures-main/") -> bytes:
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as z:
        for nom, contenu in fichiers.items():
            z.writestr(racine + nom, contenu)
    return tampon.getvalue()


def projet_existant(tmp_path) -> Path:
    p = tmp_path / "projet"
    (p / "config").mkdir(parents=True)
    (p / "src").mkdir()
    (p / "pyproject.toml").write_text("ancien")
    (p / "src" / "a.py").write_text("ancien")
    (p / "config" / "profil.yaml").write_text("MON PROFIL")
    (p / "config" / "cv.pdf").write_text("MON CV")
    (p / ".env").write_text("MOTEUR_IA=abonnement")
    return p


def test_url_archive():
    assert url_archive("moi/depot") == "https://github.com/moi/depot/archive/refs/heads/main.zip"


def test_appliquer_archive_racine_et_proteges(tmp_path):
    p = projet_existant(tmp_path)
    modifies = appliquer_archive(archive({"pyproject.toml": "nouveau", "src/a.py": "nouveau", "src/b.py": "b",
                                          "config/profil.yaml": "PROFIL DU DEPOT", ".env": "X=1"}), p)
    assert (p / "src" / "a.py").read_text() == "nouveau" and (p / "src" / "b.py").read_text() == "b"
    assert (p / "config" / "profil.yaml").read_text() == "MON PROFIL"
    assert (p / "config" / "cv.pdf").read_text() == "MON CV" and (p / ".env").read_text() == "MOTEUR_IA=abonnement"
    assert "src/a.py" in modifies and "config/profil.yaml" not in modifies


@pytest.mark.parametrize("contenu", [b"pas un zip", archive({"src/a.py": "sans pyproject"}),
                                     archive({"pyproject.toml": "x", "../evade.py": "x"})])
def test_archive_invalide_ne_touche_rien(tmp_path, contenu):
    p = projet_existant(tmp_path)
    with pytest.raises(MiseAJourImpossible):
        appliquer_archive(contenu, p)
    assert (p / "src" / "a.py").read_text() == "ancien" and not (tmp_path / "evade.py").exists()


def test_fichier_disparu_supprime(tmp_path):
    p = projet_existant(tmp_path)
    appliquer_archive(archive({"pyproject.toml": "1", "src/a.py": "1", "src/vieux.py": "1"}), p)
    appliquer_archive(archive({"pyproject.toml": "2", "src/a.py": "2"}), p)
    assert not (p / "src" / "vieux.py").exists() and (p / "config" / "profil.yaml").exists()


def test_commande_mettre_a_jour_echec_reseau(tmp_path, capsys):
    p = projet_existant(tmp_path)

    def coupe(*a, **kw):
        raise httpx.ConnectError("hors ligne")
    assert commande_mettre_a_jour(p, telecharger=coupe, depot="moi/depot") == 1
    assert "Mise à jour impossible" in capsys.readouterr().err
    assert (p / "src" / "a.py").read_text() == "ancien"


def test_commande_mettre_a_jour_ok(tmp_path):
    p = projet_existant(tmp_path)
    appels = []

    def telecharger(url, **kw):
        return httpx.Response(200, content=archive({"pyproject.toml": "n", "src/a.py": "n"}),
                              request=httpx.Request("GET", url))

    def executer(cmd, **kw):
        appels.append(cmd)
        return subprocess.CompletedProcess(cmd, 0)
    assert commande_mettre_a_jour(p, telecharger=telecharger, executer=executer, depot="moi/depot") == 0
    assert appels[0][-1] == "sync" and appels[1][-2:] == ["candidatures", "installer"]


def test_depot_non_configure(tmp_path, capsys):
    assert commande_mettre_a_jour(tmp_path, depot="VOTRE-COMPTE/assistant-candidatures") == 1
    assert "DEPOT_GITHUB" in capsys.readouterr().err


def test_scripts_installation_coherents():
    sh = (RACINE / "install.sh").read_text()
    ps = (RACINE / "install.ps1").read_text()
    assert re.search(r'^REPO="([^"]+)"', sh, re.M).group(1) == DEPOT_GITHUB
    assert re.search(r'^\$Repo = "([^"]+)"', ps, re.M).group(1) == DEPOT_GITHUB
    for script in (sh, ps):
        assert script.index("candidatures configurer") < script.index("candidatures installer")
        assert "playwright install chromium" in script
    assert subprocess.run(["sh", "-n", str(RACINE / "install.sh")]).returncode == 0


def test_profils_enregistres_proteges():
    from candidatures.mise_a_jour import _protege
    assert _protege("config/profils/stage-2027.yaml") and _protege("config/profil.avant-web.yaml")
