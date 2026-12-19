import json
import os
import sys

import pytest

from refshell import cli


@pytest.fixture(autouse=True)
def isolated_home(monkeypatch, tmp_path):
    home = tmp_path / "RefShell home"
    monkeypatch.setenv("REFSHELL_HOME", str(home))
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)
    for key in list(os.environ):
        if key.upper().startswith("AWS_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "aws-config"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "aws-credentials"))
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    for key in (
        "GROQ_API_KEY",
        "OPENAI_API_KEY",
        "REFSHELL_AI_PROVIDER",
        "REFSHELL_GROQ_MODEL",
        "REFSHELL_OPENAI_MODEL",
    ):
        monkeypatch.delenv(key, raising=False)
    return home


@pytest.fixture
def ref(monkeypatch, capsys):
    def invoke(*args, status=0):
        monkeypatch.setattr(sys, "argv", ["ref", "--json", *map(str, args)])
        code = cli.main()
        captured = capsys.readouterr()
        assert not captured.err
        assert code == status, captured.out[:1000]
        assert "\x1b" not in captured.out
        response = json.loads(captured.out)
        assert response["ok"] == (code == 0)
        return response["data"] if code == 0 else response["error"]["code"]

    return invoke
