"""Installation des tâches automatiques : scans à 8h, 13h et 18h, découverte du lundi et page web permanente.

macOS : agents launchd. Windows : Planificateur de tâches (XML importé par schtasks), sans fenêtre de console.
"""
import os
import plistlib
import subprocess
import sys
import time
from pathlib import Path
from xml.sax.saxutils import escape

LABEL_SCAN = "com.assistant-candidatures.scan"
LABEL_WEB = "com.assistant-candidatures.web"
LABEL_DECOUVERTE = "com.assistant-candidatures.decouverte"
HEURES_SCAN = (8, 13, 18)
DOSSIER_AGENTS = Path.home() / "Library" / "LaunchAgents"
TACHES_WINDOWS = {"scan": "AssistantCandidatures-scan", "decouverte": "AssistantCandidatures-decouverte",
                  "web": "AssistantCandidatures-web"}
DATE_DEPART = "2026-01-05"  # un lundi


def executable_projet(projet: Path, systeme: str = sys.platform) -> list[str]:
    if systeme == "win32":  # pythonw : aucune fenêtre de console
        return [str(projet / ".venv" / "Scripts" / "pythonw.exe"), "-m", "candidatures"]
    return [str(projet / ".venv" / "bin" / "candidatures")]


def generer_plists(executable: Path, projet: Path, data_dir: Path) -> dict[str, bytes]:
    logs = data_dir / "logs"
    commun = {"WorkingDirectory": str(projet),
              "EnvironmentVariables": {"PATH": f"{Path.home() / '.local' / 'bin'}:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin"}}
    scan = {"Label": LABEL_SCAN, "ProgramArguments": [str(executable), "scan"],
            "StartCalendarInterval": [{"Hour": h, "Minute": 0} for h in HEURES_SCAN],
            "StandardOutPath": str(logs / "scan.launchd.log"), "StandardErrorPath": str(logs / "scan.launchd.log"),
            **commun}
    web = {"Label": LABEL_WEB, "ProgramArguments": [str(executable), "web"], "RunAtLoad": True, "KeepAlive": True,
           "StandardOutPath": str(logs / "web.launchd.log"), "StandardErrorPath": str(logs / "web.launchd.log"),
           **commun}
    decouverte = {"Label": LABEL_DECOUVERTE, "ProgramArguments": [str(executable), "decouvrir"],
                  "StartCalendarInterval": {"Weekday": 1, "Hour": 7, "Minute": 30},
                  "StandardOutPath": str(logs / "decouverte.launchd.log"),
                  "StandardErrorPath": str(logs / "decouverte.launchd.log"), **commun}
    return {LABEL_SCAN: plistlib.dumps(scan), LABEL_WEB: plistlib.dumps(web), LABEL_DECOUVERTE: plistlib.dumps(decouverte)}


def _quotidien(heure: int, minute: int = 0) -> str:
    return (f"<CalendarTrigger><StartBoundary>{DATE_DEPART}T{heure:02d}:{minute:02d}:00</StartBoundary>"
            "<Enabled>true</Enabled><ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay></CalendarTrigger>")


def _xml_tache(declencheurs: str, commande: list[str], argument: str, projet: Path, limite: str) -> str:
    arguments = " ".join([*commande[1:], argument])
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Assistant Candidatures : {escape(argument)}</Description></RegistrationInfo>
  <Triggers>{declencheurs}</Triggers>
  <Principals><Principal id="Author"><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <ExecutionTimeLimit>{limite}</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author"><Exec>
    <Command>{escape(commande[0])}</Command>
    <Arguments>{escape(arguments)}</Arguments>
    <WorkingDirectory>{escape(str(projet))}</WorkingDirectory>
  </Exec></Actions>
</Task>
"""


def generer_taches_windows(commande: list[str], projet: Path) -> dict[str, str]:
    scan = "".join(_quotidien(h) for h in HEURES_SCAN)
    decouverte = (f"<CalendarTrigger><StartBoundary>{DATE_DEPART}T07:30:00</StartBoundary><Enabled>true</Enabled>"
                  "<ScheduleByWeek><WeeksInterval>1</WeeksInterval><DaysOfWeek><Monday /></DaysOfWeek>"
                  "</ScheduleByWeek></CalendarTrigger>")
    web = "<LogonTrigger><Enabled>true</Enabled></LogonTrigger>"
    return {TACHES_WINDOWS["scan"]: _xml_tache(scan, commande, "scan", projet, "PT2H"),
            TACHES_WINDOWS["decouverte"]: _xml_tache(decouverte, commande, "decouvrir", projet, "PT1H"),
            TACHES_WINDOWS["web"]: _xml_tache(web, commande, "web", projet, "PT0S")}


def _domaine() -> str:
    return f"gui/{os.getuid()}"


def installer(projet: Path, data_dir: Path, systeme: str = sys.platform, executer=subprocess.run) -> list[Path]:
    commande = executable_projet(projet, systeme)
    if not Path(commande[0]).exists():
        raise FileNotFoundError(f"{commande[0]} introuvable : lancez d'abord `uv sync` dans {projet}")
    (data_dir / "logs").mkdir(parents=True, exist_ok=True)
    if systeme == "win32":
        return _installer_windows(commande, projet, data_dir, executer)
    DOSSIER_AGENTS.mkdir(parents=True, exist_ok=True)
    ecrits = []
    for label, contenu in generer_plists(Path(commande[0]), projet, data_dir).items():
        chemin = DOSSIER_AGENTS / f"{label}.plist"
        executer(["launchctl", "bootout", f"{_domaine()}/{label}"], capture_output=True)
        chemin.write_bytes(contenu)
        _bootstrap(chemin, executer)
        ecrits.append(chemin)
    return ecrits


def _bootstrap(chemin: Path, executer, essais: int = 5) -> None:
    """bootout est asynchrone : on réessaie le temps que l'ancien service (page web) s'arrête."""
    for essai in range(essais):
        try:
            executer(["launchctl", "bootstrap", _domaine(), str(chemin)], check=True, capture_output=True)
            return
        except subprocess.CalledProcessError:
            if essai == essais - 1:
                raise
            time.sleep(1)


def _installer_windows(commande: list[str], projet: Path, data_dir: Path, executer) -> list[Path]:
    dossier = data_dir / "taches"
    dossier.mkdir(parents=True, exist_ok=True)
    ecrits = []
    for nom, xml in generer_taches_windows(commande, projet).items():
        chemin = dossier / f"{nom}.xml"
        chemin.write_text(xml, encoding="utf-16")
        executer(["schtasks", "/Create", "/TN", nom, "/XML", str(chemin), "/F"], check=True, capture_output=True)
        ecrits.append(chemin)
    executer(["schtasks", "/End", "/TN", TACHES_WINDOWS["web"]], capture_output=True)  # relance avec le nouveau code
    executer(["schtasks", "/Run", "/TN", TACHES_WINDOWS["web"]], capture_output=True)
    return ecrits


def desinstaller(systeme: str = sys.platform, executer=subprocess.run) -> list[Path | str]:
    if systeme == "win32":
        for nom in TACHES_WINDOWS.values():
            executer(["schtasks", "/Delete", "/TN", nom, "/F"], capture_output=True)
        return list(TACHES_WINDOWS.values())
    supprimes = []
    for label in (LABEL_SCAN, LABEL_WEB, LABEL_DECOUVERTE):
        chemin = DOSSIER_AGENTS / f"{label}.plist"
        executer(["launchctl", "bootout", f"{_domaine()}/{label}"], capture_output=True)
        if chemin.exists():
            chemin.unlink()
            supprimes.append(chemin)
    return supprimes
