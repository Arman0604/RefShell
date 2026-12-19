"""Cross-check English plans against the installed command tree without live services."""

from datetime import UTC, datetime

import click
import pytest

from refshell.adapters import filesystem as fs
from refshell.console import Output
from refshell.core.config import load_settings
from refshell.core.models import Collection, CommandResult, DockerObject, Reference, RefError
from refshell.core.references import References
from refshell.interactive.catalog import Plan
from refshell.interactive.dispatch import commands, dispatch
from refshell.interactive.intent import plan_view, read_request
from refshell.interactive.phrases import session_phrase
from refshell.interactive.router import route
from refshell.interactive.session import State
from refshell.interactive.tools import Context

# (English, exact planned command, requires interactive review)
CASES = [
    ("check my installation", "ref doctor", False),
    ("please save my current directory as home", "ref pin . --as home", True),
    ("Show me my references", "ref list", False),
    ("What is the path of @readme?", "ref show '@readme.path'", False),
    ("Tell me more about @readme", "ref inspect '@readme'", False),
    ("Forget the alias @readme", "ref forget '@readme'", True),
    ("list files here", "ref ls .", False),
    ("list files here and save them as allFiles", "ref ls . --save allFiles", True),
    ("could you open @readme?", "ref open '@readme'", True),
    ("run git status", "ref run -- git status", True),
    ("capture git status as worktree", "ref capture '@worktree' -- git status", True),
    (
        "resolve errors from @test and save as issues",
        "ref resolve '@test' --type file --save issues",
        True,
    ),
    ("list Docker containers", "ref select --type container", True),
    ("list Kubernetes pods in namespace team", "ref select --type pod --namespace team", True),
    ("show AWS EC2 instances in us-east-1", "ref select --type ec2 --region us-east-1", True),
    ("list S3 buckets in ap-south-1", "ref select --type s3 --region ap-south-1", True),
    ("list RDS databases in eu-west-1", "ref select --type rds --region eu-west-1", True),
    ("create group docs from @files", "ref group create docs --from '@files'", True),
    ("Label @readme as important", "ref tag '@readme' important", True),
    ("remove the tag important from @readme", "ref untag '@readme' important", True),
    ("find everything tagged important", "ref find --tag important", False),
    (
        "leave a note on @readme saying Check This Later",
        "ref note '@readme' 'Check This Later'",
        True,
    ),
    ("set owner of @readme to Team Blue", "ref meta set '@readme' owner 'Team Blue'", True),
    ("get metadata owner of @readme", "ref meta get '@readme' owner", False),
    ("unset owner on @readme", "ref meta unset '@readme' owner", True),
    ("preview AI discovery", "ref ai discover --preview --no-runtime", True),
    ("what happens if I stop @web?", "ref ai impact 'docker stop app'", False),
    ("scan project relationships", "ref graph discover --project . --no-runtime", True),
    ("show the project graph", "ref graph show --project .", False),
    ("What does @readme need?", "ref dependencies '@readme'", False),
    ("what depends on @readme?", "ref dependents '@readme'", False),
    (
        "follow @readme to repository and save as repo",
        "ref follow '@readme' --to repository --save repo",
        True,
    ),
    (
        "enrich @readme with git status and last commit",
        "ref enrich '@readme' --with 'git.status,git.lastCommit'",
        True,
    ),
    ("show Docker ports for @web", "ref enrich '@web' --with docker.ports", True),
    ("review plan abc123abc123", "ref plan show abc123abc123", False),
    ("apply plan abc123abc123", "ref apply abc123abc123", True),
    ("list src and tests in parallel", "ref merge 'ls src' 'ls tests' --parallel", True),
    (
        "check conflicts between ls build and mkdir build",
        "ref merge 'ls build' 'mkdir build' --parallel --ai --dry-run",
        True,
    ),
    ("show the last 25 lines of logs for @web", "ref logs '@web' --tail 25", False),
    ("preview restart of @web", "ref restart '@web' --dry-run", False),
    ("show changes for the last 2 hours", "ref timeline . --last 2h --all", True),
    ("start tracking this project", "ref track . --metadata-only", True),
    ("check tracking status", "ref track-status .", False),
    ("review privacy report", "ref privacy inspect .", False),
    ("preview purge of tracking history", "ref privacy purge .", False),
    ("make a folder called reports", "mkdir reports", True),
    ("generate a group called docs from @files", "ref group create docs --from '@files'", True),
    ("present the path of @readme", "ref show '@readme.path'", False),
    (
        "please tag @readme with important and review now",
        "ref tag '@readme' --tag 'important,review'",
        True,
    ),
    ("hey could you list my references for me?", "ref list", False),
    ("please add a note to @readme saying Review now?", "ref note '@readme' 'Review now?'", True),
    ("show #important", "ref find --tag important", False),
    ("obtain metadata owner for @readme", "ref meta get '@readme' owner", False),
]


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    refs = References(load_settings())
    file = tmp_path / "readme.txt"
    file.write_text("readme")
    refs.pin(str(file), "readme", False)
    refs.store.save(Collection(count=1), "files", members=[fs.local(file)])
    refs.store.save(
        DockerObject(kind="container", context="fixture", scope="a" * 64, name="app", id="b" * 64),
        "web",
    )
    refs.store.save(
        CommandResult(
            cwd=str(tmp_path),
            started_at="2026-01-12",
            ended_at="2026-01-12",
            duration_ms=1,
            truncated=False,
            exit_code=1,
            operation="capture",
        ),
        "test",
        output=("", ""),
    )
    monkeypatch.setattr("refshell.ai.intent.interpret", lambda *_: pytest.fail("cloud"))
    return State(fs.local(tmp_path)), refs


def test_every_command(workspace):
    state, refs = workspace
    problems = []
    tested = {"ask", "shell"}  # entry points exercised by the CLI and session tests
    for phrase, expected, approval in CASES:
        try:
            assert route(phrase).kind == "natural_language", route(phrase)
            ctx = Context(state, refs)
            plan = read_request(phrase, ctx, Output())
            assert isinstance(plan, Plan), plan
            row = plan_view(plan, ctx, datetime.now(UTC))["steps"][0]
            assert row["command"] == expected, row["command"]
            assert row["approval_required"] == approval
            tested.add(expected.removeprefix("ref ").split()[0])
        except Exception as exc:
            problems.append((phrase, str(exc)[:160]))
    assert not problems, str(problems)
    for name, command in commands().commands.items():
        assert name in tested, name
        if isinstance(command, click.Group):
            for sub in command.commands:
                assert any(c.startswith("ref " + name + " " + sub) for _, c, _ in CASES), (
                    name,
                    sub,
                )


def test_approved_actions(workspace, monkeypatch, tmp_path):
    state, refs = workspace
    monkeypatch.setattr(Output, "interactive", lambda _: True)
    monkeypatch.setattr(Output, "confirm_files", lambda *_: True)

    def run(text):
        assert dispatch(text, state, refs) == 0

    def readme():
        return refs.store.lookup(Reference.parse("@readme"))

    run("please label @readme as important")
    assert "important" in readme().tags
    run("remove the tag important from @readme")
    assert not readme().tags
    run("set owner of @readme to Team Blue")
    assert readme().metadata["owner"] == "Team Blue"
    run("unset owner on @readme")
    assert "owner" not in readme().metadata
    run("tag @readme with important and review")
    assert set(readme().tags) == {"important", "review"}
    run("create group docs from @files")
    assert refs.store.lookup(Reference.parse("@docs")).resource.count == 1
    run("make a folder called reports")
    assert (tmp_path / "reports").is_dir()
    run("list files here and save them as listing")
    assert refs.store.lookup(Reference.parse("@listing")).resource.count >= 2
    run("forget the alias @readme")
    assert refs.store.alias_target("readme") is None
    assert (tmp_path / "readme.txt").is_file()


def test_decline_and_scope(workspace, monkeypatch, tmp_path):
    state, refs = workspace
    monkeypatch.setattr(Output, "interactive", lambda _: True)
    monkeypatch.setattr(Output, "confirm_files", lambda *_: False)
    for text in (
        "forget the alias @readme",
        "make a folder called denied",
        "start tracking here",
        "list AWS EC2 instances in us-east-1",
        "apply plan abc123abc123",
    ):
        with pytest.raises(RefError, match="Cancelled"):
            dispatch(text, state, refs)
    assert refs.store.alias_target("readme")
    assert not (tmp_path / "denied").exists()


def test_session_phrases():
    for prose, expected in [
        ("where am I?", "pwd"),
        ("can you show my current folder?", "pwd"),
        ("please leave refshell", "exit"),
        ("clear the screen", "clear"),
        ("what can you do?", "help"),
        ("how do I use graph show?", "help graph show"),
        ("go to @folder", "cd @folder"),
        ("reset my context", ":clear-context"),
        ("clear my command history", ":clear-history"),
        ("exit after saving", "exit after saving"),
    ]:
        assert session_phrase(prose) == expected


def test_english_merge_and_discovery(workspace, tmp_path, monkeypatch, capsys):
    state, refs = workspace
    monkeypatch.setattr(Output, "interactive", lambda *_: True)
    monkeypatch.setattr(Output, "confirm_files", lambda *_: True)
    for folder in ("src", "tests"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / (folder + ".txt")).touch()
    assert dispatch("list src and tests in parallel", state, refs) == 0
    assert "merge" in capsys.readouterr().out.lower()
    assert dispatch("check conflicts between ls generated and mkdir generated", state, refs) == 0
    assert not (tmp_path / "generated").exists()
    assert dispatch("scan project relationships", state, refs) == 0
    assert dispatch("show the project graph", state, refs) == 0
    assert dispatch("preview AI discovery", state, refs) == 0


def test_keyless_entrypoints(ref, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert ref("ask", "what is my RefShell version?") == ref("--version")
    assert ref("ask", "what can you do?") == ref("--help")
    assert ref("ask", "list Docker containers", status=5) == "approval_refused"
    assert (
        ref("ask", "check tracking status", "--dry-run")["steps"][0]["operation"] == "track_status"
    )
