import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock

import pytest

from refshell import diagnostics
from refshell.core import config


def test_settings_and_clock(isolated_home, monkeypatch):
    isolated_home.mkdir()
    (isolated_home / "config.toml").write_text("plain = true")
    settings = config.load_settings()
    assert settings.data_dir == isolated_home
    assert settings.config_file.parent == isolated_home
    assert settings.preferences.plain
    assert not settings.using_defaults
    now = datetime(2026, 1, 2, tzinfo=UTC)
    monkeypatch.setattr(diagnostics, "version", lambda package: "1.2.3")
    report = diagnostics.diagnose(settings, clock=lambda: now)
    assert report.checked_at == now
    assert all(check.status == "installed" for check in report.checks[-3:])


def test_default_dirs(tmp_path, monkeypatch):
    monkeypatch.delenv("REFSHELL_HOME")
    monkeypatch.setattr(config, "user_config_path", lambda *a, **kw: tmp_path / "config")
    monkeypatch.setattr(config, "user_data_path", lambda *a, **kw: tmp_path / "data")
    settings = config.load_settings()
    assert settings.data_dir == tmp_path / "data"
    assert settings.config_file == tmp_path / "config" / "config.toml"
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("override", ["", ".", "../relative"])
def test_refuse_cwd_dependent_home(override, monkeypatch):
    monkeypatch.setenv("REFSHELL_HOME", override)
    with pytest.raises(config.ConfigError, match="absolute"):
        config.load_settings()


def test_docker_launcher_and_context(monkeypatch, tmp_path):
    bin_dir = tmp_path / "test bin"
    bin_dir.mkdir()
    for name in ("docker", "docker.exe", "docker.cmd"):
        path = bin_dir / name
        path.touch(mode=0o755)
    monkeypatch.setenv("PATH", str(bin_dir))
    expected = bin_dir / ("docker.exe" if os.name == "nt" else "docker")
    run = Mock(return_value=subprocess.CompletedProcess([], 0, b"tcp://secret-sentinel:8888"))
    monkeypatch.setattr(subprocess, "run", run)
    report = diagnostics.diagnose(config.load_settings())
    run.assert_called_once()
    argv = run.call_args.args[0]
    assert Path(argv[0]) == expected
    assert argv[1:3] == ["context", "inspect"]
    assert run.call_args.kwargs["timeout"] == 3
    assert "secret-sentinel" not in str(report)
    assert any(c.name == "Docker daemon" and c.status == "skipped" for c in report.checks)


def test_docker_timeout(monkeypatch):
    run = Mock(side_effect=subprocess.TimeoutExpired("docker", 3))
    monkeypatch.setattr(subprocess, "run", run)
    checks = diagnostics._docker_context("docker")
    assert checks[0].status == "unknown"
    assert checks[1].status == "skipped"


def test_remote_host_is_never_contacted(monkeypatch):
    monkeypatch.setenv("DOCKER_HOST", "ssh://private-host")
    run = Mock()
    monkeypatch.setattr(subprocess, "run", run)
    checks = diagnostics._docker_context("docker")
    run.assert_not_called()
    assert all(c.status == "skipped" for c in checks)
    assert "private-host" not in str(checks)


@pytest.mark.parametrize("present", [True, False])
def test_local_endpoint_check(monkeypatch, present):
    if os.name == "nt":
        monkeypatch.setenv("DOCKER_HOST", "npipe:////./pipe/test")
        monkeypatch.setattr(Path, "exists", lambda p: present)
    else:
        monkeypatch.setenv("DOCKER_HOST", "unix:///tmp/test.sock")
        monkeypatch.setattr(Path, "is_socket", lambda p: present)
    checks = diagnostics._docker_context("docker")
    assert checks[0].status == "local"
    assert checks[1].status == ("detected" if present else "unknown")


def test_ignore_working_directory(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", os.pathsep.join([".", str(tmp_path), ""]))
    for filename in ("docker", "docker.exe"):
        (tmp_path / filename).touch(mode=0o755)
    run = Mock()
    monkeypatch.setattr(subprocess, "run", run)
    diagnostics.diagnose(config.load_settings())
    run.assert_not_called()
