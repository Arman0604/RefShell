import json
import socket
import subprocess
import sys
from importlib.metadata import version

import pytest

from refshell import cli


@pytest.fixture
def invoke(monkeypatch, capsys):
    def run(*args, status=0):
        monkeypatch.setattr(sys, "argv", ["ref", *args])
        assert cli.main() == status
        output = capsys.readouterr()
        assert "\x1b" not in output.out + output.err
        return output

    return run


@pytest.mark.parametrize(
    ("args", "key", "expected"),
    [
        ([], "help", "doctor"),
        (["--help"], "help", "--json"),
        (["doctor", "--help"], "help", "ref doctor"),
        (["--version"], "version", version("refshell")),
    ],
)
def test_help_and_version_offline(invoke, monkeypatch, isolated_home, args, key, expected):
    def forbidden(*args, **kwargs):
        pytest.fail("Help attempted external work")

    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(cli, "load_settings", forbidden)
    assert expected in invoke(*args).out
    assert expected in json.loads(invoke("--json", *args).out)["data"][key]
    assert not isolated_home.exists()


def test_root_help_uses_shell_guide(invoke):
    guide = invoke("--help").out
    assert "RefShell Help" in guide and "Basic idea" in guide and "Quick start" in guide
    assert invoke("-h").out == invoke().out == guide
    assert "ref pin" in invoke("pin", "--help").out


def test_doctor_missing_tools(invoke, isolated_home, monkeypatch):
    monkeypatch.setattr(socket, "socket", lambda *a: pytest.fail("Unexpected network access"))
    output = invoke("--json", "doctor")
    assert not output.err
    envelope = json.loads(output.out)
    assert envelope == {
        "schema_version": 1,
        "ok": True,
        "data": envelope["data"],
        "warnings": [],
        "error": None,
    }
    checks = {c["name"]: c["status"] for c in envelope["data"]["checks"]}
    assert checks["Python"] == "available"
    for name in ("Git", "Docker", "VS Code", "Node.js"):
        assert checks[name] == "missing"
    assert checks["Docker daemon"] == "skipped"
    assert "Add git to PATH" in invoke("doctor").out
    assert not isolated_home.exists()


@pytest.mark.parametrize("command", ["unknown", "--unknown", "doctor"])
def test_usage_error(invoke, command):
    output = invoke("--json", command, "secret-sentinel", status=2)
    envelope = json.loads(output.out)
    assert envelope["ok"] is False
    assert envelope["data"] is None
    assert envelope["error"]["code"] == "invalid_arguments"
    assert "secret-sentinel" not in output.out
    text = invoke(command, "extra", status=2)
    assert "ref --help" in text.err
    assert not text.out


@pytest.mark.parametrize(
    "bad", [b"plain = 1", b"plain = ", b"\xff", b" " * 65537, b'token = "secret-sentinel"']
)
def test_config_error_is_safe(invoke, isolated_home, bad):
    isolated_home.mkdir()
    (isolated_home / "config.toml").write_bytes(bad)
    output = invoke("--debug", "--json", "doctor", status=7)
    assert "secret-sentinel" not in output.out
    assert not output.err
    error = json.loads(output.out)["error"]
    assert error["code"] == "config_error"
    assert error["exception"] == "ConfigError"
    assert "config.toml" in error["message"]
    assert "doctor" in invoke("--help").out


def test_internal_failure(invoke, monkeypatch):
    def fail(_settings):
        raise RuntimeError("secret-sentinel")

    monkeypatch.setattr(cli, "diagnose", fail)
    output = invoke("--debug", "doctor", status=7)
    assert "RuntimeError" in output.err
    assert "secret-sentinel" not in output.err
    assert "Traceback" not in output.err


def test_terminal_and_plain_preference(invoke, monkeypatch, isolated_home):
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setenv("NO_COLOR", "1")
    assert "RefShell diagnostics" in invoke("doctor").out
    isolated_home.mkdir()
    (isolated_home / "config.toml").write_text("plain = true")
    assert "RefShell diagnostics" not in invoke("doctor").out
