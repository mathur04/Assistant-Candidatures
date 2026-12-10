from pathlib import Path

import httpx

from candidatures.cli import main, preparer_sources
from candidatures.config import EntrepriseSuivie, Lieu, Poste, Profil, Settings
from candidatures.modeles import Contrat


def profil(**kw):
    return Profil(postes=[Poste(intitule="dev")], lieu=Lieu(ville="Lyon", code_postal="69001"),
                  contrats=[Contrat.CDI], cv=Path("cv"), **kw)


def test_sources_sans_cles(tmp_path, conn):
    p = profil(entreprises_suivies=[EntrepriseSuivie(nom="A", url="https://jobs.lever.co/a"),
                                    EntrepriseSuivie(nom="B", url="https://www.welcometothejungle.com/fr/companies/b")])
    s = Settings(data_dir=tmp_path, chemin_grands_groupes=tmp_path / "absent.yaml")
    sources, par_source, non_prises = preparer_sources(s, p, None, httpx.Client(), conn)
    assert [x.nom for x in sources] == ["ent:A"]
    assert par_source == {"france_travail": "Non configurée", "adzuna": "Non configurée"}
    assert non_prises == ["B (https://www.welcometothejungle.com/fr/companies/b)"]


def test_sources_avec_cles(tmp_path, conn):
    s = Settings(data_dir=tmp_path, ft_client_id="i", ft_client_secret="s", adzuna_app_id="a", adzuna_app_key="k",
                 chemin_grands_groupes=tmp_path / "absent.yaml")
    sources, par_source, _ = preparer_sources(s, profil(), None, httpx.Client(), conn)
    assert [x.nom for x in sources] == ["france_travail", "adzuna"] and par_source == {}


def test_preparer_sources_depuis_registre(tmp_path, conn):
    from candidatures.registre import Categorie, StatutEntreprise, ajouter_entreprise
    from candidatures.sources.flux import SourceSuccessFactors, SourceTalentsoft
    from candidatures.sources.generique import SourceGenerique
    y = tmp_path / "g.yaml"
    y.write_text("- {nom: Voltalia, url: 'https://voltalia-career.talent-soft.com'}\n"
                 "- {nom: Engie, url: 'https://jobs.engie.com', outil: successfactors}\n")
    ajouter_entreprise(conn, "PME proposée", "https://p.fr/jobs", Categorie.PME, StatutEntreprise.PROPOSEE, "decouverte")
    ajouter_entreprise(conn, "PME suivie", "https://s.fr/jobs", Categorie.PME, StatutEntreprise.SUIVIE, "manuelle")
    s = Settings(data_dir=tmp_path, chemin_grands_groupes=y)
    sources, par_source, _ = preparer_sources(s, profil(), None, httpx.Client(), conn, client_ia=object())
    types = {x.nom: type(x) for x in sources}
    assert types == {"ent:Voltalia": SourceTalentsoft, "ent:Engie": SourceSuccessFactors, "ent:PME suivie": SourceGenerique}
    assert {x.nom: x.filtre_intitule for x in sources} == {"ent:Voltalia": True, "ent:Engie": True, "ent:PME suivie": False}
    assert all(getattr(x, "entreprise_id", None) for x in sources)
    sources, par_source, _ = preparer_sources(s, profil(), None, httpx.Client(), conn, client_ia=None)
    assert par_source["ent:PME suivie"] == "Clé Anthropic absente" and "ent:PME suivie" not in [x.nom for x in sources]


def test_decouvrir_sans_cle_code_1(tmp_path, monkeypatch, capsys):
    import shutil
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "d"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config").mkdir()
    shutil.copy(Path(__file__).parent.parent / "config" / "profil.exemple.yaml", tmp_path / "config" / "profil.yaml")
    assert main(["decouvrir"]) == 1
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err


def test_scan_profil_invalide_code_1(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "d"))
    monkeypatch.setenv("CHEMIN_PROFIL", str(tmp_path / "absent.yaml"))
    monkeypatch.chdir(tmp_path)
    assert main(["scan"]) == 1
    assert "Profil introuvable" in capsys.readouterr().err


def test_etape_email_erreur_smtp_ne_plante_pas(monkeypatch, tmp_path, capsys):
    import smtplib

    from candidatures.cli import etape_email

    def plante(*a):
        raise smtplib.SMTPAuthenticationError(535, b"bad")
    monkeypatch.setattr("candidatures.cli.envoyer_resume", plante)
    assert etape_email(None, Settings(data_dir=tmp_path)) is False
    assert "Email non envoyé" in capsys.readouterr().out


def test_etape_email_desactive(monkeypatch, tmp_path):
    from candidatures.cli import etape_email
    monkeypatch.setattr("candidatures.cli.envoyer_resume", lambda *a: (_ for _ in ()).throw(AssertionError))
    assert etape_email(None, Settings(data_dir=tmp_path, email_actif=False)) is False


def test_preparer_sources_abonnement(tmp_path, conn, monkeypatch):
    from candidatures.registre import Categorie, StatutEntreprise, ajouter_entreprise
    from candidatures.sources.generique import SourceGenerique
    ajouter_entreprise(conn, "PME suivie", "https://s.fr/jobs", Categorie.PME, StatutEntreprise.SUIVIE, "manuelle")
    s = Settings(data_dir=tmp_path, chemin_grands_groupes=tmp_path / "absent.yaml", moteur_ia="abonnement",
                 claude_bin="/opt/claude")
    sources, par_source, _ = preparer_sources(s, profil(), None, httpx.Client(), conn)
    assert [type(x) for x in sources] == [SourceGenerique]
    monkeypatch.setattr("shutil.which", lambda nom: None)
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    s.claude_bin = None
    sources, par_source, _ = preparer_sources(s, profil(), None, httpx.Client(), conn)
    assert sources == [] and par_source["ent:PME suivie"] == "Claude Code introuvable"


def test_scan_abonnement_passe_un_noteur_lot(tmp_path, monkeypatch, capsys):
    import shutil
    import candidatures.scan as scan_mod
    from candidatures.scan import RapportScan
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "d"))
    monkeypatch.setenv("MOTEUR_IA", "abonnement")
    monkeypatch.setenv("CLAUDE_BIN", "/opt/claude")
    monkeypatch.setenv("EMAIL_ACTIF", "false")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config").mkdir()
    shutil.copy(Path(__file__).parent.parent / "config" / "profil.exemple.yaml", tmp_path / "config" / "profil.yaml")
    (tmp_path / "config" / "cv.txt").write_text("CV")
    p = (tmp_path / "config" / "profil.yaml")
    p.write_text(p.read_text().replace('cv: "config/cv.pdf"', 'cv: "config/cv.txt"'))
    recu = {}

    def faux_scan(conn, profil, sources, geo, noteur, plafond, position=None, rapport=None, **kw):
        recu.update(kw, plafond=plafond)
        rapport.quota_atteint = True
        return rapport
    monkeypatch.setattr(scan_mod, "executer_scan", faux_scan)
    monkeypatch.setattr("candidatures.geo.Geocodeur.commune", lambda *a: None)
    assert main(["scan"]) == 0
    assert callable(recu["noteur_lot"]) and recu["plafond"] == 150
    sortie = capsys.readouterr().out
    assert "Quota Claude atteint : reprise au prochain scan" in sortie and "coût équivalent" in sortie


def test_main_sans_console(monkeypatch, tmp_path):
    import runpy

    import pytest
    import sys
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(sys, "argv", ["candidatures", "desinstaller"])
    monkeypatch.setattr("candidatures.installer.desinstaller", lambda: [])
    with pytest.raises(SystemExit) as e:
        runpy.run_module("candidatures", run_name="__main__")
    assert e.value.code == 0
    assert "desinstaller" in [p.stem for p in (tmp_path / "logs").glob("*.log")]


def _projet(tmp_path, monkeypatch, moteur):
    import shutil
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "d"))
    monkeypatch.setenv("MOTEUR_IA", moteur)
    monkeypatch.setenv("EMAIL_ACTIF", "false")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "cle-ignoree-en-mode-aucun")
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config").mkdir()
    shutil.copy(Path(__file__).parent.parent / "config" / "profil.exemple.yaml", tmp_path / "config" / "profil.yaml")
    (tmp_path / "config" / "cv.txt").write_text("CV")
    p = tmp_path / "config" / "profil.yaml"
    p.write_text(p.read_text().replace('cv: "config/cv.pdf"', 'cv: "config/cv.txt"'))


def test_scan_mode_aucun(tmp_path, monkeypatch, capsys):
    import candidatures.scan as scan_mod
    _projet(tmp_path, monkeypatch, "aucun")
    recu = {}

    def faux_scan(conn, profil, sources, geo, noteur, plafond, position=None, rapport=None, **kw):
        recu.update(kw, noteur=noteur, plafond=plafond)
        return rapport
    monkeypatch.setattr(scan_mod, "executer_scan", faux_scan)
    monkeypatch.setattr("candidatures.geo.Geocodeur.commune", lambda *a: None)
    assert main(["scan"]) == 0
    assert recu["noteur"] is None and recu["noteur_lot"] is None and recu["plafond"] == 0
    sortie = capsys.readouterr().out
    assert "Mode sans Claude : offres filtrées mais non notées." in sortie and "Clé Anthropic" not in sortie


def test_preparer_sources_aucun(tmp_path, conn):
    from candidatures.registre import Categorie, StatutEntreprise, ajouter_entreprise
    ajouter_entreprise(conn, "PME suivie", "https://s.fr/jobs", Categorie.PME, StatutEntreprise.SUIVIE, "manuelle")
    s = Settings(data_dir=tmp_path, chemin_grands_groupes=tmp_path / "absent.yaml", moteur_ia="aucun")
    sources, par_source, _ = preparer_sources(s, profil(), None, httpx.Client(), conn, client_ia=object())
    assert sources == [] and par_source["ent:PME suivie"] == "Non disponible sans Claude"


def test_decouvrir_mode_aucun(tmp_path, monkeypatch, capsys):
    _projet(tmp_path, monkeypatch, "aucun")
    assert main(["decouvrir"]) == 1
    assert "La découverte d'entreprises a besoin de Claude (MOTEUR_IA=aucun)." in capsys.readouterr().err


def test_main_configurer(monkeypatch, tmp_path):
    recu = []
    monkeypatch.setattr("candidatures.assistant.commande_configurer", lambda projet: recu.append(projet) or 0)
    monkeypatch.chdir(tmp_path)
    assert main(["configurer"]) == 0 and recu == [tmp_path.resolve()]
