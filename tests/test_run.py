import json
import os
import sys
from pathlib import Path

import pytest

from refshell import cli
from refshell.adapters import launch


@pytest.fixture
def invoke(monkeypatch, capsys):
    def run(*args, status=0):
        monkeypatch.setattr(sys, "argv", ["ref", "--json", *map(str, args)])
        rc = cli.main()
        output = capsys.readouterr()
        assert not output.err
        assert rc == status, output.out[:500]
        result = json.loads(output.out)
        assert result["ok"] == (rc == 0)
        return result

    run("pin", "tool:" + sys.executable, "--as", "py")
    return run


def test_argv(invoke, tmp_path, monkeypatch):
    project = tmp_path / "one folder & echo"
    project.mkdir()
    path = project / "文档 hello.txt"
    path.touch()
    invoke("ls", project, "--save", "@files")
    monkeypatch.chdir(tmp_path)
    literal = "text with spaces & echo hacked > unexpected.txt ; $(echo hi) ' \""
    result = invoke(
        "run",
        "--",
        "@py.path",
        "-c",
        "import json,sys;print(json.dumps(sys.argv[1:]))",
        "@files[0].path",
        "@files[0].size",
        literal,
        "@@unexpanded",
        "xyz@py",
        "--",
        "--help",
    )
    data = result["data"]
    assert data["exit_code"] == 0 and not data["truncated"]
    assert json.loads(data["stdout"]) == [
        str(path.resolve()),
        "0",
        literal,
        "@unexpanded",
        "xyz@py",
        "--",
        "--help",
    ]
    assert not (tmp_path / "unexpected.txt").exists()


def test_complete_preflight(invoke, tmp_path, monkeypatch):
    project = tmp_path / "folder"
    project.mkdir()
    (project / "-v").touch()
    invoke("ls", project, "--save", "files")
    monkeypatch.setattr(
        launch.subprocess, "Popen", lambda *a, **kw: pytest.fail("unexpected launch")
    )
    for token, expected, status in [
        ("@files", "collection_argument", 2),
        ("@missing", "missing_reference", 3),
        ("@files[0].name", "unsafe_argument", 5),
        ("@files[0].bad", "unknown_property", 2),
    ]:
        assert invoke("run", "--", "@py", token, status=status)["error"]["code"] == expected
    assert invoke("run", "--", "@files[0].path", status=2)["error"]["code"] == "invalid_tool"
    assert invoke("run", "@py", status=2)["error"]["code"] == "missing_boundary"
    assert invoke("run", "--", "unknown", status=4)["error"]["code"] == "missing_tool"


def test_child_failure(invoke):
    result = invoke(
        "run",
        "--",
        "@py",
        "-c",
        "import sys;print('out');print('err',file=sys.stderr);sys.exit(3)",
        status=3,
    )
    assert result["error"]["code"] == "child_failed"
    assert result["data"]["exit_code"] == 3
    assert result["data"]["stdout"].strip() == "out"
    assert result["data"]["stderr"].strip() == "err"


def test_timeout(invoke):
    result = invoke(
        "run", "--timeout", "1", "--", "@py", "-c", "import time;time.sleep(30)", status=6
    )
    assert result["error"]["code"] == "timeout"


def test_bounded_streams(invoke):
    code = "import sys;print('x'*400000);print('y'*400000,file=sys.stderr)"
    data = invoke("run", "--", "@py", "-c", code)["data"]
    assert data["truncated"]
    assert data["stdout"] == "x" * launch.MAX_BYTES
    assert data["stderr"] == "y" * launch.MAX_BYTES


def test_stale_executable(invoke, tmp_path, monkeypatch):
    path = tmp_path / ("fixture.exe" if os.name == "nt" else "fixture")
    path.touch(mode=0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    invoke("pin", "tool:fixture", "--as", "fixture")
    path.rename(tmp_path / "renamed")
    path.touch(mode=0o755)
    monkeypatch.setattr(
        launch.subprocess, "Popen", lambda *a, **kw: pytest.fail("unexpected launch")
    )
    assert invoke("run", "--", "@fixture", status=3)["error"]["code"] == "stale_reference"
    monkeypatch.chdir(tmp_path)
    assert invoke("pin", "tool:fixture", status=4)["error"]["code"] == "missing_tool"


def test_plain_output(monkeypatch, capsys):
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "ref",
            "run",
            "--",
            str(Path(sys.executable)),
            "-c",
            "import sys; print('stdout');print('stderr', file=sys.stderr)",
        ],
    )
    assert cli.main() == 0
    output = capsys.readouterr()
    assert output.out.strip() == "stdout"
    assert output.err.strip() == "stderr"
