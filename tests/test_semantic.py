"""Phase 9. Real CLI and SQLite, isolated filesystem, Docker and model doubles."""

import json
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from refshell import cli
from refshell.adapters import docker
from refshell.adapters import filesystem as fs
from refshell.ai import providers
from refshell.ai.contracts import Findings, Schedule
from refshell.console import Output
from refshell.core.config import load_settings
from refshell.core.models import DockerObject, RefError
from refshell.core.references import References
from refshell.core.storage import Store
from refshell.execution import ledger, runner
from refshell.graph import discovery, evidence, manifests, repository

DEMO = Path(__file__).parents[1] / "examples/merge_demo"
NODE = shutil.which("node")
RESTART = "docker restart postgres-db"


@pytest.fixture
def demo(tmp_path, monkeypatch):
    target = shutil.copytree(DEMO, tmp_path / "private demo")
    monkeypatch.chdir(target)
    for key in ("REFSHELL_AI_PROVIDER", "GROQ_API_KEY", "REFSHELL_GROQ_MODEL", "OPENAI_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    return target


@pytest.fixture
def engine(demo, isolated_home, monkeypatch):
    obj = DockerObject(
        kind="container", context="fixture", scope="a" * 64, id="b" * 64, name="postgres-db"
    )
    fixture = SimpleNamespace(item=obj, health="healthy", events=[], failure=None)
    root = discovery.project(demo)
    snapshot = evidence.Snapshot(root)
    folder = snapshot.add(root, demo.name)
    services = manifests.discover(snapshot)
    container = snapshot.add(obj, obj.name)
    snapshot.link(folder, container, "contains", "observed", "docker", "compose.working_dir")
    snapshot.link(
        services["database"], container, "contains", "inferred", "docker", "compose.service"
    )
    repository.save(Store(isolated_home), snapshot)
    tool = fs.local(Path(sys.executable), executable=True)
    session = docker.Session(tool, "fixture", obj.scope)
    monkeypatch.setattr(docker.Session, "connect", lambda: session)
    monkeypatch.setattr(
        docker.Session,
        "details",
        lambda self, *args: {"id": fixture.item.id, "name": fixture.item.name, "status": "running"},
    )
    monkeypatch.setattr(docker, "pin", lambda kind, name: fixture.item)
    monkeypatch.setattr(docker, "health", lambda *a: fixture.health)
    monkeypatch.setattr(fs, "program", lambda name: tool)
    external = runner._external

    async def execute(spec, out, err):
        fixture.events.append(spec.operation)
        if fixture.failure == spec.operation:
            return 1
        if spec.operation == "docker.health":
            return await external(spec, out, err)
        return 0

    monkeypatch.setattr(runner, "_external", execute)
    return fixture


def preview(ref, *commands, extra=()):
    return ref("merge", *commands, "--ai", "--dry-run", *extra)


def approve(monkeypatch):
    monkeypatch.setattr(
        Output, "approve_plan", lambda self, plan, key: key == "approve " + plan.digest[:12]
    )


def test_offline_plan_cli_and_single_use(demo, ref, monkeypatch):
    plan = ref("merge", "ls created", "mkdir created", "--ai", "--parallel", "--save", "@result")
    pid = plan["plan_id"]
    assert plan["status"] == "pending" and plan["mode"] == "sequential"
    assert [r["operation"] for r in plan["tasks"]] == ["mkdir", "ls"]
    assert not (demo / "created").exists()
    assert ref("plan", "show", pid) == plan
    assert ref("apply", pid, status=5) == "approval_refused"
    assert not (demo / "created").exists()
    approve(monkeypatch)
    result = ref("apply", pid)
    assert (demo / "created").is_dir() and result["plan_id"] == pid
    assert ref("plan", "show", pid)["result_id"] == result["resource_id"]
    assert ref("apply", pid, status=5) == "plan_unavailable"
    assert ref("inspect", "@result")["resource_id"] == result["resource_id"]


def test_script_plan(engine, ref, monkeypatch):
    data = preview(ref, RESTART, "npm test", extra=["--parallel"])
    assert not data["blocked"], data["blockers"]
    assert not engine.events
    assert data["hazards"] == [{"before": 1, "after": 2, "reason": "availability"}]
    assert [s["operation"] for s in data["tasks"]] == [
        "docker.restart",
        "docker.health",
        "npm.test",
    ]
    restart, check, test = data["tasks"]
    assert restart["argv"][-1] == engine.item.id
    assert check["added"] and check["timeout"] == 30
    assert "Health.Status" in check["argv"][-2] and test["after"] == [3]
    assert "observed edge" in test["evidence"][-1] and "package.json" in test["evidence"][0]
    approve(monkeypatch)
    result = ref("apply", data["plan_id"])
    assert engine.events == ["docker.restart", "docker.health", "npm.test"]
    assert all(t["exit_code"] == 0 for t in result["items"])
    assert ref("plan", "show", data["plan_id"])["status"] == "succeeded"


@pytest.mark.parametrize(
    "case",
    ["authored", "pretest", "hash", "escaped", "missing", "probe", "contradiction", "unknown"],
)
def test_blocked_never_runs(engine, demo, ref, monkeypatch, case):
    package = demo / "package.json"
    data = json.loads(package.read_text())
    commands = [RESTART, "npm test"]
    if case == "authored":
        data["scripts"]["test"] = "node arbitrary.js"
    if case == "pretest":
        data["scripts"]["pretest"] = "echo unsafe"
    if case == "hash":
        (demo / "database.test.cjs").write_text("require('node:child_process')")
    if case == "escaped":
        data["scripts"]["test"] = "node --check ../other.js"
    if case == "missing":
        ref("graph", "discover", "--no-runtime")
    if case == "probe":
        engine.health = "none"
    if case == "contradiction":
        commands = [RESTART, RESTART]
    if case == "unknown":
        commands = ["docker rm postgres-db", "ls"]
    package.write_text(json.dumps(data))
    plan = preview(ref, *commands)
    assert plan["blocked"] and plan["blockers"]
    approve(monkeypatch)
    assert ref("apply", plan["plan_id"], status=5) == "plan_unavailable"
    assert not engine.events


@pytest.mark.parametrize("case", ["id", "context", "graph", "script", "expiry", "tamper"])
def test_stale_rejected(engine, ref, demo, monkeypatch, isolated_home, case):
    plan = preview(ref, RESTART, "npm test")
    pid = plan["plan_id"]
    approve(monkeypatch)
    if case == "id":
        engine.item = engine.item.model_copy(update={"id": "c" * 64})
    elif case == "context":
        session = docker.Session.connect()
        monkeypatch.setattr(
            docker.Session, "connect", lambda: docker.Session(session.tool, "other", "f" * 64)
        )
    elif case == "graph":
        ref("graph", "discover", "--no-runtime")
    elif case == "script":
        (demo / "package.json").write_text("{}")
    elif case == "expiry":
        monkeypatch.setattr(ledger, "time", SimpleNamespace(time=lambda: plan["expires_at"] + 1))
        assert ref("apply", pid, status=5) == "approval_expired"
        assert ref("plan", "show", pid)["status"] == "expired"
        return
    else:

        def change(self, view, phrase):
            with Store(isolated_home).connect(write=True) as db:
                db.execute("UPDATE plans SET body='{}' WHERE plan_id=?", (pid,))
            return True

        monkeypatch.setattr(Output, "approve_plan", change)
        assert ref("apply", pid, status=5) == "plan_unavailable"
        assert not engine.events
        return
    assert ref("apply", pid, status=3) in ("stale_plan", "stale_reference", "stale_context")
    assert ref("plan", "show", pid)["status"] == "invalidated"
    assert not engine.events


@pytest.mark.parametrize("failure", ["docker.restart", "timeout", "npm.test"])
def test_partial_result_no_retry(engine, ref, monkeypatch, capsys, failure):
    if failure == "timeout":
        engine.health = "starting"
    engine.failure = failure
    data = preview(ref, RESTART, "npm test", extra=["--timeout", "1"])
    approve(monkeypatch)
    pid = data["plan_id"]
    monkeypatch.setattr(sys, "argv", ["ref", "--json", "apply", pid])
    assert cli.main() == 6
    rows = json.loads(capsys.readouterr().out)["data"]["items"]
    if failure == "timeout":
        assert rows[1]["status"] == "timeout"
    if failure != "npm.test":
        assert rows[-1]["status"] == "skipped" and "npm.test" not in engine.events
    assert engine.events.count("docker.restart") == 1
    assert ref("plan", "show", pid)["status"] == "failed"
    assert ref("apply", pid, status=5) == "plan_unavailable"


def test_race(demo, ref):
    pid = preview(ref, "ls", "ls .")["plan_id"]
    barrier = Barrier(2)

    def consent(*args):
        barrier.wait(timeout=5)
        return True

    def apply(_):
        try:
            return ledger.apply(References(load_settings()), pid, consent, None)[0]
        except RefError as exc:
            return exc.code

    with ThreadPoolExecutor(2) as pool:
        assert set(pool.map(apply, range(2))) == {0, "plan_unavailable"}


@pytest.mark.skipif(not NODE, reason="Optional local Node installation missing")
def test_real_node_syntax_check(demo, ref, monkeypatch):
    monkeypatch.setenv("PATH", str(Path(NODE).parent))
    monkeypatch.setenv("NODE_OPTIONS", "--require=missing-file")
    plan = preview(ref, "npm run build", "ls")
    assert plan["mode"] == "parallel" and not plan["blocked"]
    approve(monkeypatch)
    assert ref("apply", plan["plan_id"])["items"][0]["exit_code"] == 0


class FakeAgent:
    def __init__(self):
        self.requests = []
        self.findings = {"hazards": [{"before": 1, "after": 2, "reason": "availability"}]}
        self.order = {
            "steps": [
                {"step_id": 1, "after": []},
                {"step_id": 3, "after": [1]},
                {"step_id": 2, "after": [3]},
            ]
        }

    async def ask(self, schema, payload):
        self.requests.append((schema, json.loads(payload)))
        assert schema in (Findings, Schedule)
        return self.findings if schema is Findings else self.order


@pytest.fixture
def agent(monkeypatch):
    pytest.importorskip("langgraph.graph")
    fake = FakeAgent()
    monkeypatch.setattr(providers, "GroqProvider", lambda *args: fake)
    monkeypatch.setenv("GROQ_API_KEY", "gsk_fixturecredential")
    monkeypatch.setattr(
        Output, "approve_ai", lambda self, question, phrase: phrase.startswith("send ")
    )
    monkeypatch.setattr(Output, "interactive", lambda self: True)
    return fake


def test_cloud_reasoning_and_egress(engine, agent, ref, demo):
    data = preview(ref, RESTART, "npm test", extra=["--provider", "groq"])
    assert data["analysis"].startswith("Groq") and not data["blocked"]
    assert [r[0] for r in agent.requests] == [Findings, Schedule]
    facts = agent.requests[0][1]["tasks"]
    assert facts[1]["requires"][0] in facts[0]["writes"]
    assert [1, 3] in agent.requests[1][1]["precedence"]
    payload = json.dumps([r[1] for r in agent.requests])
    for forbidden in [
        "fixturecredential",
        "postgres-db",
        engine.item.id,
        "database.test.cjs",
        str(demo),
        "private demo",
        "package.json",
    ]:
        assert forbidden not in payload
    assert not engine.events


@pytest.mark.parametrize(
    ("attack", "error"),
    [
        ("omitted", "unverified_hazards"),
        ("reversed", "unverified_hazards"),
        ("wrong_effect", "unverified_hazards"),
        ("extra", "invalid_plan"),
        ("omitted_health", "invalid_plan"),
        ("cycle", "invalid_plan"),
        ("before_ready", "invalid_plan"),
        ("duplicate", "invalid_plan"),
        ("shell", "ai_response"),
        ("approve", "ai_response"),
        ("timeout", "ai_timeout"),
    ],
)
def test_adversarial_plans(engine, agent, ref, attack, error, isolated_home):
    steps = agent.order["steps"]
    if attack == "omitted":
        agent.findings["hazards"] = []
    if attack == "reversed":
        agent.findings["hazards"][0].update(before=2, after=1)
    if attack == "wrong_effect":
        agent.findings["hazards"][0]["reason"] = "worktree"
    if attack == "extra":
        steps.append({"step_id": 4, "after": [2]})
    if attack == "omitted_health":
        steps.pop(1)
    if attack == "cycle":
        steps[0]["after"] = [2]
    if attack == "before_ready":
        agent.order["steps"] = [
            {"step_id": 1, "after": []},
            {"step_id": 2, "after": [1]},
            {"step_id": 3, "after": [2]},
        ]
    if attack == "duplicate":
        steps[-1]["step_id"] = 1
    if attack == "shell":
        steps[0]["argv"] = ["docker", "rm", "other"]
    if attack == "approve":
        agent.order["approved"] = True
    if attack == "timeout":
        agent.ask = Mock(side_effect=TimeoutError)
    code = 6 if error in ("ai_response", "ai_timeout") else 5
    assert ref("merge", RESTART, "npm test", "--ai", "--provider", "groq", status=code) == error
    assert not engine.events
    with Store(isolated_home).connect() as db:
        assert not db.execute("SELECT 1 FROM plans").fetchall()


def test_decline_cloud(engine, agent, ref, monkeypatch):
    monkeypatch.setattr(Output, "approve_ai", lambda *args: False)
    assert ref("merge", RESTART, "npm test", "--ai", "--provider", "groq", status=5) == "ai_consent"
    assert not agent.requests and not engine.events


def test_dry_run_prevents_execution(demo, monkeypatch, ref):
    monkeypatch.setattr(Output, "interactive", lambda self: True)
    approve(monkeypatch)
    plan = preview(ref, "mkdir safe", "ls safe")
    assert plan["status"] == "pending" and not (demo / "safe").exists()
    assert ref("merge", "mkdir safe", "ls safe", "--ai")["items"][0]["status"] == "succeeded"
    assert (demo / "safe").is_dir()


def test_labelled_pairs(engine, demo, ref, monkeypatch):
    from refshell.adapters import git
    from refshell.core.models import Worktree

    repo = Worktree(path=str(demo), common_dir=str(demo / ".git"), fingerprint="fixture")
    monkeypatch.setattr(git, "worktree", lambda cwd: repo)
    monkeypatch.setattr(git, "check_filters", lambda *a, **k: None)
    monkeypatch.setattr(git, "resolve", lambda *a: "c" * 40)
    (demo / "other").mkdir()
    cases = [
        (RESTART, "npm test", "availability"),
        ("npm test", RESTART, "availability"),
        ("git switch next", "npm run build", "worktree"),
        ("npm test", "git switch next", "worktree"),
        ("mkdir data", "ls data", "overlap"),
        ("ls .", "mkdir data", "overlap"),
        ("docker ps", RESTART, "overlap"),
        ("git status", "git switch next", "overlap"),
        ("ls .", "ls other", None),
        (RESTART, "npm run build", None),
        ("docker ps", "npm test", None),
        ("git status", "npm run build", None),
        ("ls other", "mkdir data", None),
        ("git status", "docker ps", None),
        ("npm test", "npm run build", None),
        ("ls", "docker ps", None),
    ]
    results = []
    for a, b, expected in cases:
        data = preview(ref, a, b)
        assert not data["blocked"], data["blockers"]
        observed = next((h["reason"] for h in data["hazards"]), None)
        results.append((expected, observed))
        assert data["mode"] == ("sequential" if expected else "parallel")
    print(
        "Labeled pairs",
        len(results),
        "FP",
        sum(x is None and y is not None for x, y in results),
        "FN",
        sum(x is not None and y is None for x, y in results),
    )
    assert all(x == y for x, y in results)
    assert not engine.events


def test_script_changed_between_steps(engine, demo, ref, monkeypatch, capsys):
    pid = preview(ref, RESTART, "npm test")["plan_id"]
    original = runner._external

    async def alter(spec, out, err):
        if spec.operation == "docker.health":
            (demo / "database.test.cjs").write_text("console.log('changed')")
        return await original(spec, out, err)

    monkeypatch.setattr(runner, "_external", alter)
    approve(monkeypatch)
    monkeypatch.setattr(sys, "argv", ["ref", "--json", "apply", pid])
    assert cli.main() == 6
    assert "stale_plan" in capsys.readouterr().out
    assert engine.events == ["docker.restart", "docker.health"]


def test_text_plan_and_unsupported_input(demo, monkeypatch, ref, capsys, isolated_home):
    monkeypatch.setattr(sys, "argv", ["ref", "merge", "ls", "mkdir new", "--ai", "--dry-run"])
    assert cli.main() == 0
    text = capsys.readouterr().out
    assert "'ls .' could miss the new folder created by 'mkdir new'" in text
    assert "Nothing ran" in text and "argv" not in text and "preconditions" not in text
    monkeypatch.setattr(sys, "argv", [*sys.argv, "--details"])
    assert cli.main() == 0
    details = capsys.readouterr().out
    assert "parallel -> proposed sequential" in details and "argv" in details
    assert "preconditions" in details and "Nothing started" in details
    assert ref("merge", "ls ..", "ls", "--ai", status=5) == "project_scope"
    assert ref("merge", "ls", "mkdir demo && whoami", "--ai", status=2) == "shell_syntax"
    data = preview(ref, "python -c gsk_credential_MUST_NEVER_LEAK", "ls")
    assert data["blocked"] and "MUST_NEVER_LEAK" not in json.dumps(data)
    with Store(isolated_home).connect() as db:
        assert "MUST_NEVER_LEAK" not in "".join(db.iterdump())


@pytest.mark.parametrize("width", [44, 106])
def test_terminal_merge_preview(demo, monkeypatch, capsys, width):
    import re

    from rich.console import Console
    from rich.text import Text

    from refshell import console

    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(
        console, "Console", lambda **kw: Console(width=width, legacy_windows=False, **kw)
    )

    def render(args, code=0):
        monkeypatch.setattr(sys, "argv", ["ref", *args])
        assert cli.main() == code
        text = Text.from_ansi(capsys.readouterr().out).plain
        assert max(map(len, text.splitlines())) <= width
        return text

    args = ["merge", "ls generated", "mkdir generated", "--parallel", "--dry-run"]
    text = render([*args, "--ai"])
    assert "Merge Analysis (AI)" in text and "Dry-run: Yes" in text
    assert "Conflict Detected (Checked Locally)" in text
    table = text.split("Recommended Execution Plan")[1]
    assert table.index("mkdir generated") < table.index("ls generated")
    assert 'Create the "generated" folder.' in table and "List the contents" in table
    assert "Nothing was executed (dry-run)." in text and "Plan expires at" in text
    short = re.search(r"ref apply ([a-f0-9]{12})\b", text)[1]
    saved = render(["plan", "show", short])
    assert "Saved plan" in saved and "Dry-run: Yes" not in saved
    blocked = render(args, 5)
    assert "Plan Blocked" in blocked and "ref apply" not in blocked
    safe = render(["merge", "ls", "ls .", "--dry-run", "--ai"])
    assert "No Conflicts Detected" in safe and "(Parallel)" in safe
    assert not (demo / "generated").exists()


def test_compact_preview_and_short_id(demo, monkeypatch, capsys, ref):
    import re

    monkeypatch.setattr(
        sys,
        "argv",
        ["ref", "merge", "ls generated", "mkdir generated", "--parallel", "--ai", "--dry-run"],
    )
    assert cli.main() == 0
    text = capsys.readouterr().out
    assert "Conflict detected" in text and "'ls generated' may fail" in text
    assert "1. mkdir generated\n  2. ls generated" in text
    assert "Nothing ran" in text and not (demo / "generated").exists()
    assert all(word not in text for word in ("Task 2", "argv", "tree:", str(demo)))
    short = re.search(r"ref apply ([a-f0-9]{12})\b", text)[1]
    plan = ref("plan", "show", short)
    assert len(plan["plan_id"]) == 64 and plan["plan_id"].startswith(short)
    assert plan == ref("plan", "show", short, "--details")
    assert ref("apply", short, status=5) == "approval_refused"
    monkeypatch.setattr(sys, "argv", ["ref", "plan", "show", short, "--details"])
    assert cli.main() == 0
    assert plan["plan_id"] in capsys.readouterr().out
    approve(monkeypatch)
    assert ref("apply", short)["plan_id"] == plan["plan_id"]
    assert ref("apply", plan["plan_id"], status=5) == "plan_unavailable"


def test_short_id_collision_fails_closed(demo, isolated_home, ref):
    pid = preview(ref, "ls", "ls .")["plan_id"]
    with Store(isolated_home).connect(write=True) as db:
        other = pid[:12] + ("0" if pid[12] != "0" else "1") + pid[13:]
        db.execute(
            "INSERT INTO plans SELECT ?,body,created,expires,status,approved,result_id "
            "FROM plans WHERE plan_id=?",
            (other, pid),
        )
    assert ref("apply", pid[:12], status=3) == "ambiguous_plan"
    assert ref("plan", "show", pid[:11], status=3) == "missing_plan"
    assert ref("plan", "show", pid)["status"] == "pending"


def test_friendly_previews(engine, demo, monkeypatch, capsys):
    def render(*args, code=0):
        monkeypatch.setattr(sys, "argv", ["ref", "merge", *args, "--dry-run"])
        assert cli.main() == code
        return capsys.readouterr().out

    text = render(RESTART, "npm test", "--ai")
    assert "'npm test' needs postgres-db to be healthy" in text
    assert "2. Wait for postgres-db to be healthy (up to 30s)" in text
    assert "3. npm test" in text and engine.item.id not in text
    engine.health = "none"
    blocked = render(RESTART, "npm test", "--ai")
    assert "Plan blocked" in blocked and "healthcheck" in blocked and "ref apply" not in blocked
    safe = render("ls", "ls .", "--ai")
    assert "No conflicts detected" in safe and "Can run in parallel" in safe
    ordinary = render("ls generated", "mkdir generated", code=5)
    assert "Parallel execution blocked" in ordinary and "creates the folder" in ordinary
    assert not engine.events


@pytest.mark.parametrize("width,accept", [(44, False), (106, True)])
def test_apply_terminal_review(demo, monkeypatch, capsys, ref, width, accept):
    import io

    from rich.console import Console
    from rich.text import Text

    from refshell import console

    plan = preview(ref, "ls generated", "mkdir generated")
    short = plan["plan_id"][:12]
    answer = "approve " + short if accept else ""
    monkeypatch.setattr(sys, "stdin", io.StringIO(answer + "\n"))
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        monkeypatch.setattr(stream, "isatty", lambda: True)
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setattr(
        console, "Console", lambda **kw: Console(width=width, legacy_windows=False, **kw)
    )
    monkeypatch.setattr(sys, "argv", ["ref", "apply", short])
    assert cli.main() == (0 if accept else 5)
    captured = capsys.readouterr()
    out = Text.from_ansi(captured.out).plain
    prompt = Text.from_ansi(captured.err).plain
    assert "Apply Merge Plan" in out and "Conflict Detected" in out
    assert "Execution Order" in out and "Exact Commands to Run" in out
    first, second = out.split("Exact Commands to Run")[1].split("Task 2", 1)
    assert "mkdir generated" in first and "ls generated" in second
    assert "Depends on" in second and "Task 1" in second
    assert all("Exact argv" in card and "Checks" in card for card in (first, second))
    assert "No automatic rollback" in prompt and "Approval expires" in prompt
    assert "approve " + short in prompt and "Enter to decline" in prompt
    assert (demo / "generated").exists() == accept


def test_approval_still_shows_exact_arguments(demo, monkeypatch, capsys, ref):
    plan = preview(ref, "ls generated", "mkdir generated")
    monkeypatch.setattr(Output, "interactive", lambda self: True)
    monkeypatch.setattr(Output, "approve_ai", lambda *args: False)
    monkeypatch.setattr(sys, "argv", ["ref", "apply", plan["plan_id"][:12]])
    assert cli.main() == 5
    text = capsys.readouterr().out
    assert text.index("Conflict detected") < text.index("argv")
    assert "argv" in text and "preconditions" in text and plan["plan_id"] in text
    assert not (demo / "generated").exists()


def test_inferred_only(engine, ref, demo):
    manifest = demo / "package.json"
    data = json.loads(manifest.read_text())
    data["scripts"]["test"] = "node --check database.test.cjs"
    data["refshell"]["test"]["requires"] = ["database"]
    manifest.write_text(json.dumps(data))
    plan = preview(ref, RESTART, "npm test")
    assert plan["blocked"] and "inferred (edge" in " ".join(plan["blockers"])
    assert not engine.events


def test_noninteractive_cloud_request_stays_local(demo, ref, monkeypatch):
    adapter = Mock(side_effect=AssertionError)
    monkeypatch.setattr(providers, "GroqProvider", adapter)
    plan = ref("merge", "ls", "ls", "--ai", "--provider", "groq")
    assert plan["status"] == "pending" and "Local only" in plan["analysis"]
    adapter.assert_not_called()


def test_result_alias_drift(demo, ref, monkeypatch):
    ref("pin", "package.json", "--as", "result")
    plan = preview(ref, "ls", "mkdir output", extra=["--save", "@result", "--replace"])
    ref("pin", "compose.yaml", "--as", "result", "--replace")
    approve(monkeypatch)
    assert ref("apply", plan["plan_id"], status=3) == "stale_plan"
    assert not (demo / "output").exists()


def test_probe_transition_before_tests(engine, ref, monkeypatch):
    statuses = iter(["starting", "healthy"])

    def health(*args):
        if engine.events[-1:] == ["docker.health"]:
            return next(statuses, "healthy")
        return "starting"

    monkeypatch.setattr(docker, "health", health)
    approve(monkeypatch)
    plan = preview(ref, RESTART, "npm test")
    result = ref("apply", plan["plan_id"])
    assert result["items"][-1]["status"] == "succeeded"
    assert engine.events == ["docker.restart", "docker.health", "npm.test"]


def test_agent_independent_pair(demo, ref, agent):
    agent.findings = {"hazards": []}
    agent.order = {"steps": [{"step_id": 1, "after": []}, {"step_id": 2, "after": []}]}
    result = preview(ref, "ls", "ls .", extra=["--provider", "groq"])
    assert result["mode"] == "parallel" and not result["hazards"]
    assert len(agent.requests) == 2


def test_agent_filesystem_pair(demo, ref, agent):
    agent.findings = {"hazards": [{"before": 2, "after": 1, "reason": "overlap"}]}
    agent.order = {"steps": [{"step_id": 2, "after": []}, {"step_id": 1, "after": [2]}]}
    plan = preview(ref, "ls generated", "mkdir generated", extra=["--provider", "groq"])
    assert [r["operation"] for r in plan["tasks"]] == ["mkdir", "ls"]
    assert not (demo / "generated").exists()


def test_groq_wire_protocol(engine, ref, monkeypatch):
    httpx = pytest.importorskip("httpx")
    pytest.importorskip("langsmith")
    calls = []

    async def respond(req):
        body = json.loads(req.content)
        name = body["response_format"]["json_schema"]["name"]
        calls.append(name)
        assert body["response_format"]["json_schema"]["strict"]
        assert "postgres-db" not in req.content.decode()
        assert "fixturecredential" not in req.content.decode()
        answers = FakeAgent()
        answer = answers.findings if name == "Findings" else answers.order
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(answer)}}]
            },
        )

    original = httpx.AsyncClient.__init__

    def init(self, *args, **kwargs):
        original(self, *args, transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", init)
    monkeypatch.setattr(Output, "interactive", lambda self: True)
    monkeypatch.setattr(Output, "approve_ai", lambda self, q, key: key.startswith("send "))
    monkeypatch.setenv("GROQ_API_KEY", "gsk_fixturecredential")
    plan = preview(ref, RESTART, "npm test", extra=["--provider", "groq"])
    assert calls == ["Findings", "Schedule"] and plan["status"] == "pending"
    assert not engine.events


GIT = shutil.which("git")


@pytest.mark.skipif(not GIT or not NODE, reason="Requires Git and Node on PATH")
def test_native_git_build(demo, ref, monkeypatch):
    import os
    import subprocess

    from refshell.adapters import git

    monkeypatch.setenv("PATH", os.pathsep.join((str(Path(GIT).parent), str(Path(NODE).parent))))

    def run_git(*args):
        subprocess.run(
            [GIT, "-c", "core.hooksPath=" + os.devnull, *args],
            env=git.environment(),
            check=True,
            capture_output=True,
        )

    run_git("init", "-q")
    run_git("add", "package.json", "database.test.cjs")
    run_git(
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "commit",
        "-qm",
        "demo",
    )
    run_git("branch", "next")
    plan = preview(ref, "npm run build", "git switch next")
    assert plan["hazards"] == [{"before": 2, "after": 1, "reason": "worktree"}]
    approve(monkeypatch)
    result = ref("apply", plan["plan_id"])
    assert [row["exit_code"] for row in result["items"]] == [0, 0]
