import json
import sqlite3
import sys

from refshell import cli
from refshell.adapters import launch
from refshell.core.config import load_settings
from refshell.core.references import References


def test_failure_persisted(ref, monkeypatch, capsys, tmp_path, isolated_home):
    monkeypatch.chdir(tmp_path)
    ref("pin", "tool:" + sys.executable, "--as", "py")
    argv = [
        "capture",
        "@result",
        "--",
        "@py",
        "-c",
        "import sys;print('success stream');print('failure stream',file=sys.stderr);sys.exit(9)",
    ]
    monkeypatch.setattr(sys, "argv", ["ref", "--json", *argv])
    assert cli.main() == 9
    result = json.loads(capsys.readouterr().out)
    assert result["error"]["code"] == "child_failed"
    assert result["data"]["stderr"].strip() == "failure stream"
    assert result["data"]["duration_ms"] >= 0
    monkeypatch.chdir(tmp_path.parent)
    data = ref("inspect", "@result")
    assert data["stdout"].strip() == "success stream"
    assert data["exit_code"] == 9 and data["cwd"] == str(tmp_path.resolve())
    assert data["started_at"] <= data["ended_at"]
    assert ref("show", "@2.exit_code")["value"] == 9
    assert ref("show", "@2.stderr")["value"].strip() == "failure stream"
    assert ref("select", "--type", "command_result")["items"][0]["exit_code"] == 9
    assert "stdout" not in ref("list")["items"][1]
    monkeypatch.setattr(launch, "run", lambda *a: (_ for _ in ()).throw(AssertionError()))
    assert ref(*argv, status=2) == "duplicate_alias"
    assert ref("capture", "@result", "python", status=2) == "missing_boundary"


def test_name_taken_while_running(ref, monkeypatch):
    executions = []

    def run(tool, args, timeout):
        executions.append(args)
        References(load_settings()).pin("https://example.org", "result", False)
        return launch.Result(0, "original output", "", False)

    monkeypatch.setattr(launch, "run", run)
    assert ref("capture", "@result", "--", sys.executable, status=6) == "partial_result"
    assert len(executions) == 1
    assert ref("show", "@result")["kind"] == "url"
    assert ref("show", "@2.stdout")["value"] == "original output"


def test_output_limit_and_redaction(ref, isolated_home):
    code = (
        "import sys;print('password=SECRET123');print('x'*300000);"
        "print('api_key=SENTINEL',file=sys.stderr)"
    )
    data = ref("capture", "--", sys.executable, "-c", code, "never-store-argv")
    assert data["truncated"] and data["aliases"] == ["@1"]
    assert "[redacted]" in data["stdout"] and "SENTINEL" not in data["stderr"]
    db = sqlite3.connect(isolated_home / "store" / "refshell.sqlite3")
    sql = "".join(db.iterdump())
    db.close()
    for value in ("never-store-argv", "SENTINEL", "SECRET123"):
        assert value not in sql


def test_timeout_keeps_output(ref):
    assert (
        ref(
            "capture",
            "@slow",
            "--timeout",
            "1",
            "--",
            sys.executable,
            "-c",
            "import time;print('started',flush=True);time.sleep(30)",
            status=6,
        )
        == "timeout"
    )
    saved = ref("inspect", "@slow")
    assert saved["status"] == "timeout" and saved["timed_out"]
    assert saved["stdout"].strip() == "started"


def test_display_streams(ref, monkeypatch, capsys):
    raw = "first\r\nsecond\x1b\r\n"
    monkeypatch.setattr(launch, "run", lambda *args: launch.Result(0, raw, "warn\r\n", False))
    ref("capture", "@build", "--", sys.executable)
    assert ref("show", "@build.stdout")["value"] == raw.replace("\x1b", "")
    monkeypatch.setattr(sys, "argv", ["ref", "show", "@build.stdout"])
    assert cli.main() == 0
    assert capsys.readouterr().out == "first\nsecond\n"
    monkeypatch.setattr(sys, "argv", ["ref", "inspect", "@build"])
    assert cli.main() == 0
    output = capsys.readouterr().out
    assert "first\n" + " " * 15 + "second\n" in output and "warn\n" in output


def test_capture_text_and_replacement(ref, monkeypatch, capsys):
    ref("capture", "@a", "--", sys.executable, "--version")
    monkeypatch.setattr(
        sys,
        "argv",
        ["ref", "capture", "@a", "--replace", "--", sys.executable, "-c", "print('new')"],
    )
    assert cli.main() == 0
    output = capsys.readouterr()
    assert "new" in output.out and "@a" in output.err
    assert ref("show", "@a.stdout")["value"].strip() == "new"
    assert "Python" in ref("show", "@1.stdout")["value"]
