import json
import subprocess

import pytest
from pydantic import BaseModel

from candidatures.claude_code import ClaudeCodeIndisponible, QuotaAtteint, appeler, binaire_claude


class Reponse(BaseModel):
    score: int
    raison: str


class FauxClaude:
    def __init__(self, sortie=None, exception=None):
        self.sortie, self.exception, self.appels = sortie, exception, []

    def __call__(self, cmd, **kw):
        self.appels.append((cmd, kw))
        if self.exception:
            raise self.exception
        stdout = self.sortie if isinstance(self.sortie, str) else json.dumps(self.sortie)
        return subprocess.CompletedProcess(cmd, 0, stdout=stdout, stderr="")


def _appel(faux, **kw):
    return appeler("Note cette offre", "Tu notes.", Reponse, "claude-haiku-5-5", binaire="/bin/claude",
                   executer=faux, **kw)


def test_appel_reussi(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    faux = FauxClaude({"is_error": False, "structured_output": {"score": 80, "raison": "ok"}, "total_cost_usd": 0.002})
    r, cout = _appel(faux)
    assert r == Reponse(score=80, raison="ok") and cout == 0.002
    cmd, kw = faux.appels[0]
    assert cmd[0] == "/bin/claude" and "-p" in cmd and "--json-schema" in cmd and "--no-session-persistence" in cmd
    assert cmd[cmd.index("--model") + 1] == "claude-haiku-5-5"
    assert cmd[cmd.index("--tools") + 1] == ""
    assert cmd[cmd.index("--setting-sources") + 1] == ""
    assert json.loads(cmd[cmd.index("--json-schema") + 1])["properties"]["score"]
    assert "ANTHROPIC_API_KEY" not in kw["env"] and kw["timeout"] == 300


def test_outils_transmis():
    faux = FauxClaude({"is_error": False, "structured_output": {"score": 1, "raison": "x"}, "total_cost_usd": 0})
    _appel(faux, outils=("WebSearch",), delai=900)
    cmd, kw = faux.appels[0]
    assert cmd[cmd.index("--tools") + 1] == "WebSearch" and kw["timeout"] == 900
    assert "--allowedTools=WebSearch" in cmd  # sans autorisation, -p refuse l'outil


def test_aucun_outil_aucune_autorisation():
    faux = FauxClaude({"is_error": False, "structured_output": {"score": 1, "raison": "x"}, "total_cost_usd": 0})
    _appel(faux)
    assert not any(a.startswith("--allowedTools") for a in faux.appels[0][0])


def test_non_connecte():
    with pytest.raises(ClaudeCodeIndisponible) as e:
        _appel(FauxClaude({"is_error": True, "result": "Not logged in · Please run /login"}))
    assert not isinstance(e.value, QuotaAtteint)
    assert "claude" in str(e.value).lower() and "/login" in str(e.value)


@pytest.mark.parametrize("message", ["Prompt is too long: exceeds the model's context limit",
                                     "max_tokens: 64000 > 32000, which is the maximum allowed limit"])
def test_autre_limite_n_est_pas_un_quota(message):
    with pytest.raises(ClaudeCodeIndisponible) as e:
        _appel(FauxClaude({"is_error": True, "api_error_status": 400, "result": message}))
    assert not isinstance(e.value, QuotaAtteint)


@pytest.mark.parametrize("sortie", [
    {"is_error": True, "result": "You've hit your limit · resets 3pm (Europe/Paris)"},
    {"is_error": True, "result": "Claude AI usage limit reached|1764770400"},
    {"is_error": True, "api_error_status": 429, "result": "Too many requests"},
])
def test_quota(sortie):
    with pytest.raises(QuotaAtteint):
        _appel(FauxClaude(sortie))


@pytest.mark.parametrize("sortie", [
    "pas du json",
    {"is_error": False, "result": "texte libre"},
    {"is_error": False, "structured_output": {"score": 5}},
])
def test_sortie_invalide(sortie):
    with pytest.raises(ClaudeCodeIndisponible):
        _appel(FauxClaude(sortie))


def test_delai_depasse():
    with pytest.raises(ClaudeCodeIndisponible):
        _appel(FauxClaude(exception=subprocess.TimeoutExpired("claude", 300)))


def test_binaire_absent(monkeypatch, tmp_path):
    monkeypatch.setattr("shutil.which", lambda nom: None)
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    assert binaire_claude(None) is None
    assert binaire_claude("/opt/claude") == "/opt/claude"
    with pytest.raises(ClaudeCodeIndisponible, match="Claude Code introuvable"):
        appeler("x", "y", Reponse, "claude-haiku-5-5", executer=FauxClaude({}))


def test_binaire_claude_chemin_natif(monkeypatch, tmp_path):
    monkeypatch.setattr("shutil.which", lambda nom: None)
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    (tmp_path / ".local" / "bin").mkdir(parents=True)
    nom = "claude.exe" if __import__("sys").platform == "win32" else "claude"
    (tmp_path / ".local" / "bin" / nom).write_text("")
    assert binaire_claude(None) == str(tmp_path / ".local" / "bin" / nom)
