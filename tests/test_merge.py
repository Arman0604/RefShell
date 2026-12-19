import asyncio
import json
import sqlite3
import sys
from pathlib import Path

import pytest

from refshell import cli
from refshell.console import Output
from refshell.core.config import load_settings
from refshell.core.models import RefError
from refshell.core.references import References
from refshell.execution import plans, runner


def service():
    return References(load_settings())


def test_syntax():
    split = plans.split_command
    assert split(r'ls "C:\path with spaces"') == ["ls", r"C:\path with spaces"]
    assert split("""ls "it's here" """) == ["ls", "it's here"]
    assert split("ls @files[1].path") == ["ls", "@files[1].path"]
    for raw in (
        "",
        "ls 'bad",
        "ls .; echo",
        "mkdir a && echo b",
        "a|b",
        "ls $HOME",
        "ls *",
        "ls > a",
        "a\nb",
        "ls " + chr(96) + "whoami",
    ):
        with pytest.raises(RefError):
            split(raw)


def test_builtin_preview_and_approval(ref, tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    (project / "list here").mkdir()
    (project / "list here" / "first").touch()
    args = ["merge", 'ls "list here"', "mkdir demo", "--cwd", project, "--parallel"]
    preview = ref(*args, "--dry-run")
    assert preview["approval_required"] and not preview["blocked"]
    assert ref(*args, status=5) == "approval_refused"
    assert not (project / "demo").exists()
    assert ref("merge", "mkdir demo", "ls demo", "--cwd", project, status=5) == "merge_conflict"
    assert ref("merge", "ls .", "mkdir demo", "--cwd", project, status=5) == "merge_conflict"
    assert not (project / "demo").exists()
    monkeypatch.setattr(Output, "confirm_merge", lambda self, p: True)
    original = Path.cwd()
    rows = ref(*args, "--save", "@state", "--save-output")["items"]
    assert Path.cwd() == original
    assert (project / "demo").is_dir()
    assert rows[0]["stdout"] == "first\n" and rows[1]["exit_code"] == 0
    assert ref("show", "@state[0].stdout")["value"] == rows[0]["stdout"]
    assert ref("inspect", "@state")["items"][1]["resource_id"] == rows[1]["resource_id"]
    assert ref(*args, "--save", "@state", status=2) == "duplicate_alias"
    ref("merge", "mkdir next", "ls next", "--cwd", project, "--sequential")
    assert (project / "next").is_dir()


def test_readonly_journal_and_tagged_text(ref, tmp_path, capsys, monkeypatch, isolated_home):
    project = tmp_path / "work"
    project.mkdir()
    (project / "private_output").touch()
    monkeypatch.setattr(
        sys, "argv", ["ref", "merge", "ls", "ls .", "--cwd", str(project), "--save", "@m"]
    )
    assert cli.main() == 0
    text = capsys.readouterr().out
    for i in (1, 2):
        assert f"[{i} stdout] private_output" in text
    assert not ref("show", "@m[0]")["output_saved"]
    assert ref("show", "@m[1].stdout")["value"] == ""
    db = sqlite3.connect(isolated_home / "store" / "refshell.sqlite3")
    try:
        assert db.execute("select count(*) from executions").fetchone()[0] == 3
        assert "private_output" not in "".join(db.iterdump())
        assert db.execute("pragma foreign_key_check").fetchall() == []
    finally:
        db.close()


def test_commands_file_policy_and_failure(ref, tmp_path, monkeypatch, capsys):
    script = tmp_path / "commands.json"
    script.write_text(
        json.dumps(
            [
                [
                    sys.executable,
                    "-c",
                    "import sys;print('here');print('oops',file=sys.stderr);sys.exit(9)",
                ],
                ["mkdir", "skipped"],
            ]
        )
    )
    args = ["merge", "--commands-file", str(script), "--cwd", str(tmp_path)]
    assert ref(*args, "--parallel", status=5) == "merge_conflict"
    assert ref(*args, "--sequential", status=5) == "approval_refused"
    assert not (tmp_path / "skipped").exists()
    monkeypatch.setattr(Output, "confirm_merge", lambda self, p: True)
    monkeypatch.setattr(sys, "argv", ["ref", "--json", *args, "--sequential", "--save", "@failed"])
    assert cli.main() == 6
    data = json.loads(capsys.readouterr().out)["data"]
    first, second = data["items"]
    assert first["exit_code"] == 9
    assert first["stdout"].strip() == "here" and first["stderr"].strip() == "oops"
    assert second["status"] == "skipped" and second["exit_code"] is None
    assert not (tmp_path / "skipped").exists()
    assert ref("show", "@failed[0].exit_code")["value"] == 9
    script.write_text('[["ls"], "bad"]')
    assert ref(*args, status=2) == "invalid_command"


def make_plan(tmp_path, rows, timeout=10):
    return plans.plan(service(), rows, "sequential", 2, timeout, tmp_path, True, None, False, False)


def test_barrier_and_distinct_streams(tmp_path):
    # These fixture processes are known to coordinate only through the two test markers.
    # Use the runner directly, never grant CLI users an unknown-command override.
    code = (
        "from pathlib import Path\nimport time,sys\n"
        "me, peer = sys.argv[1:]\nPath(me).touch()\n"
        "while not Path(peer).exists(): time.sleep(.01)\n"
        "print(me);print('err-'+me,file=sys.stderr)\n"
    )
    (tmp_path / "barrier.py").write_text(code)
    rows = [[sys.executable, "barrier.py", a, b] for a, b in (("one", "two"), ("two", "one"))]
    plan = make_plan(tmp_path, rows).model_copy(update={"mode": "parallel", "workers": 2})
    run = runner.Run(service(), plan, None)
    asyncio.run(run.schedule())
    status, data = run.persist()
    assert status == 0
    a, b = data["items"]
    print("Barrier task windows (ms)", [(x["start_ms"], x["end_ms"]) for x in (a, b)])
    assert max(a["start_ms"], b["start_ms"]) <= min(a["end_ms"], b["end_ms"])
    assert [a["stdout"].strip(), b["stdout"].strip()] == ["one", "two"]
    assert [a["stderr"].strip(), b["stderr"].strip()] == ["err-one", "err-two"]


def test_flood_and_timeout(tmp_path):
    plan = make_plan(
        tmp_path,
        [
            [
                sys.executable,
                "-c",
                "import sys;print('x'*300000);print('y'*300000,file=sys.stderr)",
            ],
            [sys.executable, "-c", "import time;print('started',flush=True);time.sleep(30)"],
        ],
    )
    plan = plan.model_copy(
        update={"tasks": (plan.tasks[0], plan.tasks[1].model_copy(update={"timeout": 2}))}
    )
    status, data = runner.execute(service(), plan, lambda p: True, None)
    assert status == 6
    flood, slow = data["items"]
    assert flood["truncated"]
    assert len(flood["stdout"]) == len(flood["stderr"]) == 256 * 1024
    assert slow["timed_out"] and "started" in slow["stdout"]


def test_interrupt_cancels_active_child(tmp_path):
    plan = make_plan(
        tmp_path,
        [
            [sys.executable, "-c", "import os,time;print(os.getpid(),flush=True);time.sleep(30)"],
            ["mkdir", "never"],
        ],
    )

    async def interrupt():
        event = asyncio.Event()
        run = runner.Run(service(), plan, lambda *args: event.set())
        task = asyncio.create_task(run.schedule())
        await asyncio.wait_for(event.wait(), 8)
        task.cancel()
        await task
        return run.persist()

    code, data = asyncio.run(interrupt())
    assert code == 130 and data["items"][0]["status"] == "interrupted"
    assert not runner.psutil.pid_exists(int(data["items"][0]["stdout"]))
    assert not (tmp_path / "never").exists()


def test_expired_approval_and_rebound_reference(tmp_path, ref):
    for name in ("a", "b"):
        (tmp_path / name).mkdir()
    ref("pin", tmp_path / "a", "--as", "dir")
    plan = make_plan(tmp_path, [["ls", "@dir"], ["mkdir", "never"]])
    with pytest.raises(RefError, match="expired"):
        runner.execute(service(), plan.model_copy(update={"expires": 0}), lambda p: True, None)
    ref("pin", tmp_path / "b", "--as", "dir", "--replace")
    status, data = runner.execute(service(), plan, lambda p: True, None)
    assert status == 6 and "stale_reference" in data["items"][0]["stderr"]
    assert not (tmp_path / "never").exists()


@pytest.mark.parametrize("width", [50, 126])
def test_merge_terminal_results(tmp_path, capsys, monkeypatch, ref, width):
    from rich.console import Console
    from rich.text import Text

    from refshell import console

    monkeypatch.chdir(tmp_path)
    Path("src").mkdir()
    Path("src/[red]module.py").touch()
    Path("tests").mkdir()
    for i in range(10):
        Path(f"tests/test_{i}.py").touch()
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(
        console, "Console", lambda **kw: Console(width=width, legacy_windows=False, **kw)
    )
    monkeypatch.setattr(
        sys, "argv", ["ref", "merge", "ls src", "ls tests", "--parallel", "--save", "listings"]
    )
    assert cli.main() == 0
    text = Text.from_ansi(capsys.readouterr().out).plain
    assert "Merge Result" in text
    report = text.split("Merge Result", 1)[1]
    assert max(map(len, report.splitlines())) <= width
    assert all(
        label in report
        for label in (
            "Parallel",
            "Succeeded",
            "@listings",
            "Command Results",
            "Output Preview (stdout)",
            "[red]module.py",
            "3 more lines",
            "Total duration",
            "inspect @listings",
        )
    )
    assert "test_9.py" not in report
    assert any("ls src" in line and "ls tests" in line for line in report.splitlines()) == (
        width > 88
    )
    saved = ref("inspect", "@listings")
    for child in saved["items"]:
        assert "inspect " + child["aliases"][0] in report
        assert not child["output_saved"]


def test_merge_terminal_failed_and_skipped(monkeypatch, capsys):
    from rich.text import Text

    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    first = dict(
        aliases=("@4",),
        label="first",
        duration_ms=42,
        exit_code=9,
        status="failed",
        stdout="",
        stderr="[red]file missing",
        truncated=True,
    )
    second = dict(
        first,
        aliases=("@5",),
        label="second",
        duration_ms=0,
        exit_code=None,
        status="skipped",
        stderr="",
        truncated=False,
    )
    result = dict(
        aliases=("@6",),
        mode="sequential",
        status="failed",
        items=[first, second],
        output_saved=True,
        duration_ms=47,
        cwd="work",
        warning="Saved by number only.",
    )
    Output().merge_result(6, result)
    text = Text.from_ansi(capsys.readouterr().out).plain
    assert all(
        word in text
        for word in (
            "Failed",
            "Skipped",
            "Truncated",
            "Error Preview (stderr)",
            "[red]file missing",
            "Saved by number only.",
            "inspect @6",
            "47 ms",
        )
    )
    assert "Output Preview (stdout)" not in text
