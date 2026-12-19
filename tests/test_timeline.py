import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from rich.console import Console
from rich.text import Text

from refshell import cli, console
from refshell.core.config import load_settings
from refshell.core.models import RefError
from refshell.core.references import References
from refshell.core.storage import Store
from refshell.timeline import history
from refshell.timeline.events import Coverage, Timeline, TimelineEvent, window

GIT = shutil.which("git")
PERIOD = ("--since", "2025-02-01T00:00:00Z", "--until", "2025-02-02T00:00:00Z")


@pytest.mark.parametrize("width", [44, 110])
def test_timeline_panels(monkeypatch, capsys, width):
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(
        console, "Console", lambda **kw: Console(width=width, legacy_windows=False, **kw)
    )
    instant = datetime(2026, 12, 15, 3, 35, 57, tzinfo=UTC)
    report = Timeline(
        window=window("1h", None, None, lambda: instant),
        coverage=Coverage(
            target=".", git_available=True, status_available=True, notes=["No commit at HEAD."]
        ),
        current_changes=[
            {"index": "?", "worktree": "?", "path": f"file-{i}.txt"} for i in range(15)
        ],
    )
    console.Output().timeline(report)
    output = Text.from_ansi(capsys.readouterr().out).plain
    assert max(map(len, output.splitlines())) <= width
    assert "Timeline" in output and "Events: 0" in output
    assert "02:35:57" in output and "03:35:57" in output and "UTC" in output
    assert "No dated events" in output and "Current Changes (time unknown)" in output
    assert output.count("Untracked") == 12 and "file-12.txt" not in output
    assert "3 more changes" in output and "Coverage" in output and "No commit at HEAD." in output

    report.events.append(
        TimelineEvent(
            event_id="event",
            source="execution",
            source_id="run",
            source_time=None,
            observed_at=instant,
            summary="Merge failed",
            exit_code=1,
        )
    )
    report.current_changes = [{"index": "R", "worktree": " ", "source": "old", "path": "[red]new"}]
    report.coverage.truncated = True
    console.Output().timeline(report)
    output = Text.from_ansi(capsys.readouterr().out).plain
    assert "Events: 1" in output and "Merge failed" in output and "(exit 1)" in output
    assert "old -> [red]new" in output and "Coverage (partial)" in output
    assert "No dated events" not in output


@pytest.fixture
def project(tmp_path, monkeypatch):
    if not GIT:
        pytest.skip("Requires local Git")
    root = tmp_path / "test project"
    root.mkdir()
    monkeypatch.chdir(root)
    monkeypatch.setenv("PATH", str(Path(GIT).parent))
    for key in list(os.environ):
        if key.upper().startswith("GIT_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")

    def run(*args, hour=1):
        date = f"2025-02-01T{hour:02}:00:00Z"
        env = dict(os.environ, GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
        return subprocess.check_output([GIT, *args], text=True, timeout=15, env=env).strip()

    run("init", "-q", "-b", "main")
    run("config", "user.name", "Fixture")
    run("config", "user.email", "fixture@example.org")
    Path("first name.txt").write_text("initial")
    run("add", ".")
    run("commit", "-qm", "Initial")
    return run


def test_clock_and_sort():
    now = datetime(2025, 2, 1, tzinfo=UTC)
    for value, minutes in [("30m", 30), ("2h", 120), ("1d", 1440), (None, 1440)]:
        duration = window(value, None, None, lambda: now)
        assert duration.end == now and duration.start == now - timedelta(minutes=minutes)
    event = TimelineEvent(
        source="git",
        source_id="a",
        event_id="1",
        summary="first",
        observed_at=now,
        source_time=None,
    )
    assert event.sort_key() == (now, "git", "1")
    for args in (
        ("0h", None, None),
        ("1y", None, None),
        ("1d", "2025", None),
        (None, None, "2025"),
        (None, "2025-01-01T01:00:00", None),
        (None, "2025-02-01T01:00:00Z", None),
    ):
        with pytest.raises(RefError):
            window(*args, lambda: now)


def test_root_merge_and_dates(project, ref):
    project("switch", "-qc", "feature")
    Path("feature").write_text("feature")
    project("add", ".")
    project("commit", "-qm", "Feature", hour=2)
    project("switch", "-q", "main")
    Path("main").write_text("main")
    project("add", ".")
    project("commit", "-qm", "Main", hour=3)
    project("merge", "-q", "--no-ff", "feature", "-m", "Merge feature", hour=4)
    ref("pin", "repo:.", "--as", "repo")
    data = ref("timeline", "@repo", *PERIOD)
    root, feature, main, merge = data["events"]
    assert root["parents"] == [] and root["changes"][0]["change"] == "A"
    assert [e["summary"] for e in (feature, main, merge)] == ["Feature", "Main", "Merge feature"]
    assert merge["parents"] == [main["source_id"], feature["source_id"]]
    assert [c["path"] for c in merge["changes"]] == ["feature"]
    subset = ref(
        "timeline", ".", "--since", "2025-02-01T07:30:00+05:30", "--until", "2025-02-01T03:00:00Z"
    )
    assert subset["events"] == [feature, main]
    assert data["coverage"]["head"] == merge["source_id"]


def test_status_is_separate(project, ref, monkeypatch, capsys):
    Path("first name.txt").write_text("staged")
    project("add", ".")
    Path("first name.txt").write_text("unstaged changes")
    Path("folder").mkdir()
    Path("folder/new").touch()
    args = ("timeline", ".", "--since", "2025-02-01T09:00:00Z", "--until", "2025-02-01T10:00:00Z")
    data = ref(*args)
    assert data["events"] == [] and not data["coverage"]["snapshots_available"]
    assert data["current_changes"] == [
        {"path": "first name.txt", "index": "M", "worktree": "M"},
        {"path": "folder/new", "index": "?", "worktree": "?"},
    ]
    monkeypatch.setattr(sys, "argv", ["ref", *args])
    assert cli.main() == 0
    text = capsys.readouterr().out
    assert "No dated events" in text and "Current changes (time unknown)" in text
    assert "Staged" in text and "Unstaged" in text and "Untracked" in text


def test_renames_deletion_and_saved_history(project, ref):
    project("mv", "first name.txt", "renamed.txt")
    Path("other").touch()
    project("add", ".")
    project("commit", "-qm", "Rename token=do_not_show", hour=2)
    ref("pin", "renamed.txt", "--as", "readme")
    data = ref("timeline", "@readme", *PERIOD, "--all")
    assert "do_not_show" not in json.dumps(data)
    root, rename = data["events"]
    assert rename["changes"] == [
        {"path": "renamed.txt", "previous_path": "first name.txt", "change": "R"}
    ]
    assert ref("timeline", "@readme", *PERIOD[:-1], "2025-02-01T01:30:00Z")["events"] == [root]
    project("rm", "-q", "renamed.txt")
    project("commit", "-qm", "Remove file", hour=3)
    assert ref("timeline", "@readme", *PERIOD, status=3) == "stale_reference"
    report = ref("timeline", *PERIOD, "--save", "@changes")
    assert report["collection"]["count"] == 3 and report["events"][2]["changes"][0]["change"] == "D"
    Path("renamed.txt").write_text("new file")
    project("add", ".")
    project("commit", "-qm", "Replacement", hour=4)
    assert ref("timeline", "renamed.txt", *PERIOD)["count"] == 1
    saved = ref("inspect", "@changes[2]")
    assert saved["event_id"] == report["events"][2]["event_id"]
    assert saved["kind"] == "timeline_event" and saved["status"] == "historical"
    with pytest.raises(RefError, match="cannot be passed"):
        References(load_settings()).expand("@changes[2].summary")
    with Store(load_settings().data_dir).connect() as db:
        assert db.execute("SELECT count(*) FROM timeline_events").fetchone() == (4,)


def test_shallow_and_limits(project, ref, tmp_path, monkeypatch):
    Path("next").touch()
    project("add", ".")
    project("commit", "-qm", "Second", hour=2)
    clone = tmp_path / "shallow"
    project("clone", "-q", "--depth=1", Path.cwd().as_uri(), str(clone))
    data = ref("timeline", clone, *PERIOD)
    assert data["coverage"]["shallow"]
    assert not data["events"][0]["changes_available"] and not data["events"][0]["changes"]
    monkeypatch.setattr(history, "MAX_COMMITS", 1)
    data = ref("timeline", *PERIOD)
    assert data["coverage"]["truncated"] and data["count"] == 1


def test_configured_filter_disables_status(project, ref):
    project("config", "filter.fixture.clean", "must-never-run")
    report = ref("timeline", *PERIOD)
    assert not report["coverage"]["status_available"]
    assert "external filters" in str(report["coverage"]["notes"])
    assert report["count"] == 1


def test_out_of_order_dates_and_older_git(project, ref, monkeypatch):
    project("mv", "first name.txt", "recent")
    project("commit", "-qm", "Backdated rename", hour=0)
    period = ("--since", "2025-02-01T00:30:00Z", "--until", PERIOD[-1])
    assert ref("timeline", "recent", *period)["events"][0]["summary"] == "Initial"
    original = history.git._git

    def older_git(root, *args, **kwargs):
        if any(arg.startswith("--since-as-filter=") for arg in args):
            raise RefError("git_missing", "Unsupported option.", 3)
        return original(root, *args, **kwargs)

    monkeypatch.setattr(history.git, "_git", older_git)
    report = ref("timeline", ".", *period)
    assert [event["summary"] for event in report["events"]] == ["Initial"]
    assert "filtered a bounded log locally" in str(report["coverage"]["notes"])


def test_empty_git_folder_compact_display(project, ref, tmp_path, monkeypatch, capsys):
    new = tmp_path / "empty"
    new.mkdir()
    project("init", "-q", str(new))
    for i in range(15):
        (new / f"file{i}").touch()
    data = ref("timeline", new)
    assert data["coverage"]["head"] is None and data["coverage"]["status_available"]
    assert len(data["current_changes"]) == 15 and not data["coverage"]["truncated"]
    monkeypatch.setattr(sys, "argv", ["ref", "timeline", str(new), "--save", "@recent"])
    assert cli.main() == 0
    text = capsys.readouterr().out
    assert "No commit at HEAD" in text and "3 more changes" in text
    assert "Saved 0 dated events" in text and "@recent" in text


def test_recorded_commands_without_git(ref, tmp_path, monkeypatch):
    root = tmp_path / "work"
    child = root / "child"
    child.mkdir(parents=True)
    sibling = tmp_path / "work-other"
    sibling.mkdir()
    monkeypatch.chdir(sibling)
    ref("capture", "--", sys.executable, "-c", "print('sibling')")
    monkeypatch.chdir(child)
    ref("capture", "--", sys.executable, "-c", "print('private sentinel')")
    monkeypatch.chdir(root)
    ref("merge", "ls .", "ls child", "--sequential")
    assert ref("timeline", ".")["count"] == 0
    data = ref("timeline", ".", "--all", "--last", "30m")
    assert data["count"] == 4 and not data["coverage"]["git_available"]
    assert sorted(e["operation"] for e in data["events"]) == [
        "capture",
        "merge",
        "merge_task",
        "merge_task",
    ]
    assert "private sentinel" not in json.dumps(data)
    assert not data["coverage"]["runtime_available"]
    assert ref("timeline", "child", "--all")["count"] == 1
    assert ref("timeline", "child", "--all", *PERIOD)["count"] == 0
