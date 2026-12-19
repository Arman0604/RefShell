import json
import sys

import pytest
from rich.console import Console
from rich.text import Text

from refshell import console


@pytest.mark.parametrize("width", [44, 106])
def test_service_views(monkeypatch, capsys, width):
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(
        console, "Console", lambda **kw: Console(width=width, legacy_windows=False, **kw)
    )

    def show(view, **kwargs):
        console.Output().resource(view, **kwargs)
        result = Text.from_ansi(capsys.readouterr().out).plain
        assert max(map(len, result.splitlines())) <= width
        return result

    pod = dict(
        kind="pod", name="api", context="demo", namespace="dev", status="Running", ready="false"
    )
    out = show({"items": [pod]})
    assert all(word in out for word in ("Kubernetes pods", "Ready", "false", "Running", "dev"))
    assert "No matching resources" in show({"items": []}, selection="ec2")
    for kind in ("ec2", "rds", "s3", "aws_vpc", "aws_subnet"):
        item = dict(kind=kind, id="demo-id", region="ap-south-1", status="stored", aliases=("@db",))
        for out in (show(item), show({"items": [item]})):
            assert all(word in out for word in ("AWS", "demo-id", "ap-south-1", "stored", "@db"))
    container = dict(
        kind="container",
        name="[red]api",
        status="running",
        published_ports=[dict(host="127.0.0.1", host_port=9000, container_port=80, protocol="tcp")],
    )
    out = show({"items": [container]})
    assert "Docker containers" in out and "9000" in out and "80/tcp" in out and "[red]api" in out
    container["id"] = "abcdef01" * 8
    assert "abcdef01abcd..." in show({"items": [container]})
    assert "abcdef01abcd..." not in show(container)
    restart = dict(
        kind="container", name="api", status="pending", argv=["docker", "restart", "abc123"]
    )
    out = show({"items": [restart], "dry_run": True})
    assert "Dry run" in out and "abc123" in out and "Docker restart" in out
    console.Output(plain=True).resource(pod)
    assert "Kubernetes" not in capsys.readouterr().out
    console.Output(json_mode=True).resource(pod)
    assert json.loads(capsys.readouterr().out)["data"] == pod
