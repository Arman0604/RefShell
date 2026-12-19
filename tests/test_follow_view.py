import sys

import pytest
from rich.console import Console
from rich.text import Text

from refshell import console


@pytest.mark.parametrize("width", [44, 110])
def test_follow_collection_and_warnings(monkeypatch, capsys, width):
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setattr(
        console, "Console", lambda **kw: Console(width=width, legacy_windows=False, **kw)
    )
    row = dict(
        kind="process",
        aliases=("@2",),
        pid=23,
        name="[red]web",
        status="available",
        resource_id="id",
    )
    edge = dict(input_aliases=("@1",), output_ids=["id"], warnings=["docker_denied"])
    report = dict(
        relation="owner",
        items=[row],
        collection={"aliases": ("@owners",)},
        mapping=[edge],
        complete=False,
    )

    def show():
        console.Output().resource(report, follow=("@ports[0]", "@owners"))
        result = Text.from_ansi(capsys.readouterr().out).plain
        assert max(map(len, result.splitlines())) <= width
        return result

    output = show()
    assert all(
        word in output
        for word in (
            "@ports[0]",
            "@owners[0]",
            "Partial",
            "docker_denied",
            "[red]web",
            "PID 23",
            "inspect @owners",
            "@1 -> @owners[0]",
        )
    )
    del report["collection"]
    report["items"] = []
    edge["output_ids"] = []
    output = show()
    assert "No verified matches" in output and "docker_denied" in output
    assert "Saved As" not in output and "Next:" not in output


def test_follow_numeric_alias(monkeypatch, capsys):
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    row = dict(kind="image", aliases=("@5",), name="demo", id="abc", status="available")
    report = dict(relation="image", items=[row], mapping=[], complete=True)
    console.Output().resource(report, follow=("@app", None))
    output = Text.from_ansi(capsys.readouterr().out).plain
    assert "Saved As" not in output and "inspect @5" in output and "show @5.id" in output
    console.Output(plain=True).resource(report, follow=("@app", None))
    assert "Follow Result" not in capsys.readouterr().out
