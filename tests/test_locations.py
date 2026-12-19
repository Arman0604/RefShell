import json
import shutil
import sys
from pathlib import Path, PurePosixPath, PureWindowsPath
from unittest.mock import Mock

import pytest

from refshell import cli
from refshell.adapters import launch
from refshell.console import Output
from refshell.core import locations
from refshell.core.locations import Candidate, parse


@pytest.mark.parametrize(
    ("path_type", "error"), [(PureWindowsPath, None), (PurePosixPath, "unsupported")]
)
def test_windows_diagnostic_path(monkeypatch, path_type, error):
    monkeypatch.setattr(locations, "Path", path_type)
    text = "\x1b[31mC:\\path with spaces\\a.cpp:5\x1b[0m\r\n"
    assert list(parse(text, failed=True)) == [Candidate(r"C:\path with spaces\a.cpp", 5, 1, error)]


def test_formats_and_ambiguity():
    text = (
        "/var/my code/example.py:4:2: error: syntax\r\n"
        "tests/test_case.py:12: in test_case\n"
        'File "main.py", line 7, in main\n'
        "    at Object.<anonymous> (src/app.js:35:9)\n"
        "    at /tmp/app.js:12:4\n"
        "test.py:8: AssertionError\n"
        "file.py:10: warning: note\n"
    )
    assert list(parse(text, failed=True)) == [
        Candidate("/var/my code/example.py", 4, 2),
        Candidate("tests/test_case.py", 12, 1),
        Candidate("main.py", 7, 1),
        Candidate("src/app.js", 35, 9),
        Candidate("/tmp/app.js", 12, 4),
        Candidate("test.py", 8, 1),
    ]
    assert not list(parse("file.py:5\nat src/a.js:2:1\n", failed=False))
    assert all(c.error for c in parse("x.py:1:2:3\nx.py:0\nx.py:2:-4\nx.ts(5,2)", failed=True))


def invoke(monkeypatch, capsys, code, *args):
    monkeypatch.setattr(sys, "argv", ["ref", "--json", *args])
    assert cli.main() == code
    captured = capsys.readouterr()
    assert not captured.err
    return json.loads(captured.out)["data"]


def test_saved_traceback_and_editor(ref, monkeypatch, tmp_path, isolated_home):
    project = tmp_path / "my project"
    shutil.copytree(Path(__file__).parents[1] / "examples/resolve_demo", project)
    monkeypatch.chdir(project)
    ref("capture", "@test", "--", sys.executable, "-B", "demo.py", status=1)
    monkeypatch.chdir(tmp_path)
    result = ref("resolve", "@test", "--type", "file", "--save", "@failedFiles")
    expected = [("demo.py", 5), ("checks.py", 5), ("totals.py", 3)]
    assert [(r["name"], r["line"]) for r in result["items"]] == expected
    assert ref("show", "@failedFiles[1].line")["value"] == 5
    again = ref("resolve", "@test", "--save", "@second")
    assert again["items"] == result["items"]
    assert ref("select", "--type", "file_location", "--name", "checks*")["items"] == [
        result["items"][1]
    ]
    (isolated_home / "config.toml").write_text(f"editor = '{sys.executable}'\n")
    popen = Mock()
    monkeypatch.setattr(launch.subprocess, "Popen", popen)
    assert ref("open", "@failedFiles")["requested"] == 3
    for call, (name, line) in zip(popen.call_args_list, expected, strict=True):
        assert call.args[0][1:] == ["--reuse-window", "--goto", f"{project / name}:{line}:1"]
        assert call.kwargs["shell"] is False
    ref("pin", project / "demo.py", "--as", "plain")
    ref("open", "@plain", "--line", "2", "--column", "4")
    assert popen.call_args.args[0][-1] == f"{project / 'demo.py'}:2:4"
    assert ref("open", "@plain", "--column", "3", status=2) == "invalid_location"
    (project / "checks.py").unlink()
    popen.reset_mock()
    assert ref("open", "@failedFiles", status=6) == "partial_result"
    assert popen.call_count == 2
    assert not (project / "checks.py").exists()


def test_partial_scope_injection_and_limit(ref, monkeypatch, tmp_path, isolated_home, capsys):
    project = tmp_path / "repo"
    project.mkdir()
    monkeypatch.chdir(project)
    source = project / "good file.js"
    source.write_text("ok")
    outside = tmp_path / "outside.js"
    outside.touch()
    text = (
        "at run (good file.js:2:3)\n./good file.js:2:3\n"
        f"{source}:2:3\n../outside.js:1\nmissing.js:3\n"
        "good file.js:0\nbad; echo unexpected:5\n"
    )
    monkeypatch.setattr(launch, "run", lambda *args: launch.Result(8, text, "", False))
    ref("capture", "@out", "--", sys.executable, status=8)
    log = invoke(monkeypatch, capsys, 6, "resolve", "@out", "--save", "@safe")
    assert log["count"] == 1
    assert {row["error"] for row in log["unresolved"]} == {
        "outside_project",
        "invalid_position",
        "unsupported",
        "missing_target",
    }
    assert not (project / "missing.js").exists()
    assert ref("show", "@safe[0].column")["value"] == 3
    with monkeypatch.context() as approval:
        confirm = Mock(return_value=True)
        approval.setattr(Output, "confirm_files", confirm)
        allowed = invoke(monkeypatch, capsys, 6, "resolve", "@out", "--save", "@more")
        assert allowed["count"] == 2 and confirm.call_args.args[1] == [str(outside)]
    (isolated_home / "config.toml").write_text("open_limit = 1")
    editor = Mock()
    monkeypatch.setattr(launch, "open_editor", editor)
    assert ref("open", "@more", status=5) == "approval_refused"
    editor.assert_not_called()
    monkeypatch.setattr(Output, "confirm_files", lambda *a: True)
    assert ref("open", "@more")["requested"] == 2


def test_open_errors_preserves_exit_and_ignores_success(monkeypatch, capsys, tmp_path, ref):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "app.js").touch()
    editor = Mock()
    monkeypatch.setattr(launch, "open_editor", editor)
    args = ["capture", "--open-errors", "--", sys.executable, "-c"]
    code = "import sys;print('at fn (app.js:3:8)',file=sys.stderr)"
    success = ref(*args, code)
    assert "resolution" not in success
    editor.assert_not_called()
    data = invoke(monkeypatch, capsys, 9, *args, code + ";sys.exit(9)")
    assert data["resolution"]["requested"] == 1
    assert editor.call_args.kwargs == {"line": 3, "column": 8}
    assert ref("show", "@2.exit_code")["value"] == 9


def test_stream_arrives_before_exit(monkeypatch, capsys, tmp_path):
    monkeypatch.chdir(tmp_path)
    marker = tmp_path / "received"
    original = Output.stream

    def observe(self, channel, value):
        original(self, channel, value)
        if channel == "stdout" and "ready" in value:
            marker.touch()

    monkeypatch.setattr(Output, "stream", observe)
    script = (
        "from pathlib import Path\nimport time,sys\n"
        "print('\\x1b[32mready\\x1b[0m',flush=True)\n"
        "for _ in range(200):\n"
        " if Path('received').exists(): break\n"
        " time.sleep(.01)\n"
        "else: sys.exit(1)\n"
        "print('token=secretvalue',file=sys.stderr)\n"
    )
    monkeypatch.setattr(sys, "argv", ["ref", "capture", "--", sys.executable, "-c", script])
    assert cli.main() == 0
    output = capsys.readouterr()
    assert output.out == "ready\n"
    assert "token=[redacted]" in output.err and "secretvalue" not in output.err
