import sys

import pytest
from rich.console import Console
from rich.text import Text

from refshell import cli, console
from refshell.core.references import PartialResult


@pytest.fixture
def terminal(monkeypatch, capsys):
    monkeypatch.setenv("TERM", "xterm-256color")

    def show(report, width=50):
        monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
        monkeypatch.setattr(
            console, "Console", lambda **kw: Console(width=width, legacy_windows=False, **kw)
        )
        console.Output().resource(report, enriched="@demo")
        out = Text.from_ansi(capsys.readouterr().out).plain
        assert max(map(len, out.splitlines())) <= width
        return out

    return show


@pytest.mark.parametrize("width", [50, 160])
def test_enrich_docker(terminal, width):
    values = {
        "docker.image": {"name": "demo:v1", "id": "abc123"},
        "docker.status": "running",
        "docker.ports": [],
    }
    row = dict(
        kind="container",
        name="[red]demo",
        aliases=("@2", "@demo"),
        status="running",
        capabilities=("inspect", "logs"),
        relations=("image",),
        enrichments={k: {"value": v} for k, v in values.items()},
    )
    result = dict(fields=list(values), items=[row], updated=1)
    out = terminal(result, width)
    assert all(
        word in out
        for word in (
            "Reference",
            "Updated",
            "[red]demo",
            "running",
            "demo:v1",
            "No published ports",
            "follow @demo --to image",
        )
    )
    assert "open @demo" not in out
    assert any("Index" in line and "Target" in line for line in out.splitlines()) == (width > 100)
    row["enrichments"]["docker.ports"]["value"] = [
        dict(host="127.0.0.1", host_port=8090, container_port=80, protocol="tcp")
    ]
    out = terminal(dict(result, fields=["docker.ports"]), width)
    assert "8090" in out and "80/tcp" in out and "demo:v1" not in out


def test_enrich_empty_and_partial(terminal, monkeypatch, capsys):
    report = dict(items=[], updated=0, collection={}, fields=["git.status"])
    out = terminal(report)
    assert "0 items" in out and "empty" in out and "Index" not in out
    failed = dict(
        kind="file",
        aliases=("@2",),
        path="old.py",
        status="unavailable",
        error="stale_reference",
        enrichments={"git.status": {"value": {"state": "clean"}}},
    )
    report["items"].append(failed)
    out = terminal(report)
    assert "Failed" in out and "Not updated" in out and "Clean" not in out
    report["items"].append(
        dict(
            kind="file",
            aliases=("@3",),
            path="new.py",
            status="available",
            enrichments={"git.status": {"value": {"state": "modified", "staged": True}}},
        )
    )
    report["updated"] = 1

    def partial(*args):
        raise PartialResult(report, "Only verified resources were updated.")

    monkeypatch.setattr(cli.enrichment, "enrich", partial)
    monkeypatch.setattr(sys, "argv", ["ref", "enrich", "@files", "--with", "git.status"])
    assert cli.main() == 6
    captured = capsys.readouterr()
    out = Text.from_ansi(captured.out).plain
    assert "Partial" in out and "stale_reference" in out and "Modified (staged)" in out
    assert "inspect @files" in out and "partial_result" in captured.err


def test_enrich_error_without_rows(monkeypatch, capsys):
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setattr(sys.stderr, "isatty", lambda: True)
    monkeypatch.setattr(sys, "argv", ["ref", "enrich", "@demo", "--with", "git.unknown"])
    assert cli.main() == 2
    captured = capsys.readouterr()
    assert not captured.out
    err = Text.from_ansi(captured.err).plain
    assert "Enrichment failed" in err and "unsupported_field" in err and "help enrich" in err
