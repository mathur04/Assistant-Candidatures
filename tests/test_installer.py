import plistlib
from pathlib import Path

from candidatures.installer import LABEL_SCAN, LABEL_WEB, generer_plists


def test_plists(tmp_path):
    p = generer_plists(Path("/x/.venv/bin/candidatures"), Path("/proj"), tmp_path)
    assert {LABEL_SCAN, LABEL_WEB} <= set(p)
    scan = plistlib.loads(p[LABEL_SCAN])
    assert scan["Label"] == LABEL_SCAN
    assert scan["ProgramArguments"] == ["/x/.venv/bin/candidatures", "scan"]
    assert scan["WorkingDirectory"] == "/proj"
    assert len(scan["StartCalendarInterval"]) == 3
    assert scan["StandardOutPath"] == str(tmp_path / "logs" / "scan.launchd.log")
    web = plistlib.loads(p[LABEL_WEB])
    assert web["ProgramArguments"] == ["/x/.venv/bin/candidatures", "web"]
    assert web["KeepAlive"] is True and web["RunAtLoad"] is True
    assert web["StandardErrorPath"] == str(tmp_path / "logs" / "web.launchd.log")


def test_plists_horaires_et_decouverte(tmp_path):
    from candidatures.installer import LABEL_DECOUVERTE
    p = generer_plists(Path("/x/c"), Path("/proj"), tmp_path)
    scan = plistlib.loads(p[LABEL_SCAN])
    assert scan["StartCalendarInterval"] == [{"Hour": h, "Minute": 0} for h in (8, 13, 18)]
    d = plistlib.loads(p[LABEL_DECOUVERTE])
    assert LABEL_DECOUVERTE == "com.assistant-candidatures.decouverte"
    assert d["ProgramArguments"] == ["/x/c", "decouvrir"] and d["StartCalendarInterval"] == {"Weekday": 1, "Hour": 7, "Minute": 30}


def test_path_launchd_contient_claude_code_natif(tmp_path):
    p = plistlib.loads(generer_plists(Path("/x/c"), Path("/proj"), tmp_path)[LABEL_SCAN])
    chemins = p["EnvironmentVariables"]["PATH"].split(":")
    assert chemins[0] == str(Path.home() / ".local" / "bin")  # installateur natif de Claude Code, prioritaire
    assert "/opt/homebrew/bin" in chemins


def test_executable_windows_pythonw():
    from candidatures.installer import executable_projet
    cmd = executable_projet(Path("C:/p"), "win32")
    assert cmd == [str(Path("C:/p") / ".venv" / "Scripts" / "pythonw.exe"), "-m", "candidatures"]
    assert executable_projet(Path("/p"), "darwin") == [str(Path("/p/.venv/bin/candidatures"))]


def _xml(texte):
    import xml.etree.ElementTree as ET
    ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
    return ET.fromstring(texte), ns


def test_taches_windows():
    from candidatures.installer import TACHES_WINDOWS, generer_taches_windows
    t = generer_taches_windows(["C:/p/pythonw.exe", "-m", "candidatures"], Path("C:/p"))
    assert set(t) == set(TACHES_WINDOWS.values())
    scan, ns = _xml(t["AssistantCandidatures-scan"])
    debuts = [e.text for e in scan.findall(".//t:CalendarTrigger/t:StartBoundary", ns)]
    assert [d[-8:-3] for d in debuts] == ["08:00", "13:00", "18:00"]
    assert scan.find(".//t:Exec/t:Command", ns).text == "C:/p/pythonw.exe"
    assert scan.find(".//t:Exec/t:Arguments", ns).text.endswith("-m candidatures scan")
    assert scan.find(".//t:Exec/t:WorkingDirectory", ns).text == str(Path("C:/p"))
    assert scan.find(".//t:StartWhenAvailable", ns).text == "true"
    dec, _ = _xml(t["AssistantCandidatures-decouverte"])
    assert dec.find(".//t:ScheduleByWeek/t:DaysOfWeek/t:Monday", ns) is not None
    assert dec.find(".//t:CalendarTrigger/t:StartBoundary", ns).text.endswith("07:30:00")
    web, _ = _xml(t["AssistantCandidatures-web"])
    assert web.find(".//t:LogonTrigger", ns) is not None
    assert web.find(".//t:Settings/t:ExecutionTimeLimit", ns).text == "PT0S"


class FauxExec:
    def __init__(self):
        self.appels = []

    def __call__(self, cmd, **kw):
        import subprocess
        self.appels.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")


def test_installer_windows_appelle_schtasks(tmp_path):
    from candidatures.installer import installer
    projet = tmp_path / "p"
    (projet / ".venv" / "Scripts").mkdir(parents=True)
    (projet / ".venv" / "Scripts" / "pythonw.exe").write_text("")
    faux = FauxExec()
    ecrits = installer(projet, tmp_path / "data", systeme="win32", executer=faux)
    creations = [c for c in faux.appels if "/Create" in c]
    assert len(creations) == 3 and all(c[0] == "schtasks" and "/XML" in c and "/F" in c for c in creations)
    assert faux.appels[-1] == ["schtasks", "/Run", "/TN", "AssistantCandidatures-web"]
    assert len(ecrits) == 3 and all(p.exists() for p in ecrits)


def test_installer_windows_sans_venv(tmp_path):
    import pytest
    from candidatures.installer import installer
    with pytest.raises(FileNotFoundError):
        installer(tmp_path, tmp_path / "data", systeme="win32", executer=FauxExec())


def test_desinstaller_windows():
    from candidatures.installer import desinstaller
    faux = FauxExec()
    desinstaller(systeme="win32", executer=faux)
    assert len(faux.appels) == 3 and all(c[:2] == ["schtasks", "/Delete"] and "/F" in c for c in faux.appels)


def test_installer_mac_reessaie_bootstrap(tmp_path, monkeypatch):
    """bootout est asynchrone : un bootstrap immédiat peut échouer (code 5) le temps que l'ancien service s'arrête."""
    import subprocess

    import candidatures.installer as inst
    monkeypatch.setattr(inst, "DOSSIER_AGENTS", tmp_path / "agents")
    monkeypatch.setattr(inst.time, "sleep", lambda s: None)
    projet = tmp_path / "p"
    (projet / ".venv" / "bin").mkdir(parents=True)
    (projet / ".venv" / "bin" / "candidatures").write_text("")
    echecs = {"n": 0}

    def executer(cmd, **kw):
        if cmd[1] == "bootstrap" and echecs["n"] < 2:
            echecs["n"] += 1
            raise subprocess.CalledProcessError(5, cmd)
        return subprocess.CompletedProcess(cmd, 0)
    assert len(inst.installer(projet, tmp_path / "data", systeme="darwin", executer=executer)) == 3


def test_installer_mac_abandonne_apres_plusieurs_echecs(tmp_path, monkeypatch):
    import subprocess

    import pytest

    import candidatures.installer as inst
    monkeypatch.setattr(inst, "DOSSIER_AGENTS", tmp_path / "agents")
    monkeypatch.setattr(inst.time, "sleep", lambda s: None)
    projet = tmp_path / "p"
    (projet / ".venv" / "bin").mkdir(parents=True)
    (projet / ".venv" / "bin" / "candidatures").write_text("")

    def executer(cmd, **kw):
        if cmd[1] == "bootstrap":
            raise subprocess.CalledProcessError(5, cmd)
        return subprocess.CompletedProcess(cmd, 0)
    with pytest.raises(subprocess.CalledProcessError):
        inst.installer(projet, tmp_path / "data", systeme="darwin", executer=executer)
