"""`python -m candidatures` : utilisé par les tâches Windows (pythonw, sans console)."""
import sys

from candidatures.cli import main


def _sans_console() -> None:
    """Sous pythonw, stdout et stderr valent None : on les redirige vers un journal."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    from candidatures.config import charger_settings
    commande = next((a for a in sys.argv[1:] if not a.startswith("-")), "candidatures")
    logs = charger_settings().data_dir / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    journal = open(logs / f"{commande}.log", "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stdout or journal
    sys.stderr = sys.stderr or journal


if __name__ == "__main__":
    _sans_console()
    sys.exit(main())
