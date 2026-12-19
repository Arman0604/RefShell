"""Offline, deterministic evaluation. No provider, action, editor or host Docker."""

import json
from datetime import UTC, datetime
from pathlib import Path

from refshell.adapters import filesystem as fs
from refshell.adapters import launch
from refshell.console import Output
from refshell.core.config import load_settings
from refshell.core.models import (
    Collection,
    CommandResult,
    Commit,
    DockerObject,
    FileLocation,
    Process,
    Worktree,
)
from refshell.core.references import References
from refshell.interactive import language
from refshell.interactive.intent import plan_view, read_request
from refshell.interactive.router import route
from refshell.interactive.session import Remembered, State
from refshell.interactive.tools import Context


def test_evaluation(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        launch,
        "run",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("unexpected execution")),
    )
    folder = tmp_path / "Downloads"
    folder.mkdir()
    monkeypatch.setattr(language, "user_downloads_path", lambda: folder)
    (tmp_path / "sample.js").write_text("const x=0")
    (tmp_path / "package.json").write_text(
        '{"scripts":{"test":"node --check sample.js"},"refshell":{"test":{"requires":[]}}}'
    )
    refs = References(load_settings())
    store = refs.store
    root = fs.local(tmp_path)
    store.save(root, "project")
    files = []
    for name in ("practice", "readme"):
        p = tmp_path / (name + ".md")
        p.touch()
        files.append(fs.local(p))
        store.save(files[-1], name)
    store.save(Collection(count=2), "files", members=files)
    failed = store.save(
        Collection(count=2), "failedFiles", members=[FileLocation(file=f, line=1) for f in files]
    )
    for i, (alias, name) in enumerate([("database", "postgres-db"), ("backend", "backend")]):
        store.save(
            DockerObject(
                kind="container", context="fixture", scope="a" * 64, name=name, id=str(i) * 64
            ),
            alias,
        )
    for alias in ("test", "build"):
        store.save(
            CommandResult(
                cwd=str(tmp_path),
                started_at="2026-01-12",
                ended_at="2026-01-12",
                duration_ms=1,
                truncated=False,
                exit_code=1,
                operation="capture",
            ),
            alias,
            output=("", ""),
        )
    store.save(Process(host="fixture", pid=1, create_time=1, name="node"), "backendProcess")
    store.save(
        Commit(
            repo=Worktree(path=root.path, common_dir=root.path, fingerprint="a" * 64), hash="a" * 40
        ),
        "commit",
    )
    cases = json.loads(
        (Path(__file__).parent / "fixtures" / "intent_cases.json").read_text(encoding="utf-8")
    )
    assert len({c["input"] for c in cases}) >= 60
    assert {c["feature"] for c in cases} == set(range(1, 11))
    assert any(c["held_out"] for c in cases)
    failures = []
    for case in cases:
        state = State(root)
        if case["context"] == "after_errors":
            state.remember(
                Remembered("@failedFiles", str(failed.resource.resource_id), "collection")
            )
        ctx = Context(state, refs)
        text = case["input"]
        try:
            decision = route(text)
            if decision.kind != case["route"]:
                failures.append((text, "route", decision.kind))
            if decision.kind not in ("natural_language", "ambiguous"):
                assert (
                    "direct"
                    if decision.kind in ("refshell", "native", "session_builtin")
                    else "abstain"
                ) == case["permission"]
                continue
            result = read_request(text, ctx, Output())
            if result.kind != case["outcome"]:
                failures.append((text, result.kind))
                continue
            if result.kind != "plan":
                assert case["permission"] == "abstain"
                continue
            data = plan_view(result, ctx, datetime(2026, 1, 14, 10, tzinfo=UTC))
            ops = [step.operation for step in result.steps]
            args = []
            for s in result.steps:
                args.extend(arg for arg in (s.target, s.value, s.name) if arg is not None)
                if s.binding:
                    args.append(f"{s.binding.producer}.{s.binding.field}")
            policy = "confirm" if any(r["approval_required"] for r in data["steps"]) else "read"
            if (
                ops != case["operations"]
                or args != [a.replace("$downloads", str(folder)) for a in case["arguments"]]
                or policy != case["permission"]
            ):
                failures.append((text, ops, args, policy))
        except Exception as exc:
            failures.append((text, type(exc).__name__, str(exc)[:100]))
    assert not failures, "\n" + "\n".join(map(str, failures))
