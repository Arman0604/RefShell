import io
import json
import sqlite3
import sys
from pathlib import Path

import pytest

from refshell import cli
from refshell.adapters import docker, launch
from refshell.core.config import load_settings
from refshell.core.operations import restart
from refshell.core.references import PartialResult, References

A = "a" * 64
B = "b" * 64
IMAGE = "sha256:" + "c" * 64


class Engine:
    def __init__(self):
        self.host = "unix:///var/run/docker.sock"
        self.context = "local"
        self.engine = "1234-5678"
        self.items = {A: "dev-db", B: "dev-worker"}
        self.calls = []
        self.error = ""
        self.fail_restart = None
        self.fail_ps = False

    def run(self, tool, args, timeout):
        self.calls.append(args)

        def ok(text):
            return launch.Result(0, text + "\n", "", False)

        if args == ["context", "show"]:
            return ok(self.context)
        if args[:2] == ["context", "inspect"]:
            return ok(self.host)
        assert args[:2] == ["--context", self.context]
        op = args[2:]
        if op[0] == "info":
            if self.error:
                return launch.Result(1, "", self.error, False)
            return ok(self.engine)
        if op[0] == "ps":
            if self.fail_ps:
                return launch.Result(8, "", "private daemon error", False)
            assert "--no-trunc" in op
            if "Names" in op[-1]:
                return ok("\n".join(f"{oid}\t{name}" for oid, name in self.items.items()))
            return ok("\n".join(self.items))
        if op[:2] == ["image", "ls"]:
            return ok(IMAGE)
        if op[:2] == ["image", "inspect"]:
            return ok(json.dumps({"id": IMAGE, "tags": ["example:1"]}))
        oid = op[-1]
        if oid not in self.items:
            return launch.Result(1, "", "No such container", False)
        if op[0] == "logs":
            return ok("password=SECRET123")
        if op[0] == "restart":
            if self.fail_restart == oid:
                return launch.Result(1, "", "restart failed", False)
            return ok(oid)
        assert op[:2] == ["container", "inspect"]
        assert ".Env" not in op[3] and ".Labels" not in op[3]
        return ok(
            json.dumps(
                {
                    "id": oid,
                    "name": "/" + self.items[oid],
                    "image_id": IMAGE,
                    "image": "example:1",
                    "status": "running",
                    "Env": ["SECRET123"],
                    "Labels": {"private": "SECRET123"},
                    "ports": {
                        "5432/tcp": [{"HostIp": "127.0.0.1", "HostPort": "15432"}],
                        "80/tcp": None,
                    },
                }
            )
        )

    def restarts(self):
        return [c[-1] for c in self.calls if "restart" in c]


@pytest.fixture
def engine(monkeypatch):
    fake = Engine()
    monkeypatch.setattr(docker.fs, "program", lambda _: object())
    monkeypatch.setattr(launch, "run", fake.run)
    return fake


def test_merge_docker_effects(ref, engine, monkeypatch):
    from refshell.adapters import filesystem

    tool = filesystem.local(Path(sys.executable), executable=True)
    monkeypatch.setattr(docker.fs, "program", lambda name: tool)
    args = ["merge", "docker ps", "docker restart dev-db"]
    assert ref(*args, "--parallel", status=5) == "merge_conflict"
    info = ref(*args, "--sequential", "--dry-run")
    assert info["tasks"][1]["argv"][1:] == ["--context", "local", "restart", A]
    assert info["approval_required"] and info["conflicts"]
    assert engine.restarts() == []


def test_typed_capture_and_aliases(ref, engine, isolated_home):
    capture = ref("capture", "@inventory", "--", "docker", "ps")
    assert capture["operation"] == "docker_ps"
    assert capture["aliases"] == ["@3", "@inventory"]
    assert [r["aliases"] for r in capture["items"]] == [["@1"], ["@2"]]
    assert "SECRET123" not in str(capture)
    item = ref("pin", "@2", "--as", "worker")
    assert item["id"] == B
    assert ref("select", "--type", "container", "--name", "worker")["items"] == [item]
    assert item["published_ports"][0]["host_port"] == 15432
    assert ref("show", "@worker.id")["value"] == B
    assert ref("show", "@inventory")["rows"][1]["resource_id"] == item["resource_id"]
    assert ref("pin", "container:dev-worker")["resource_id"] == item["resource_id"]
    assert ref("logs", "@worker", "--tail", "7")["stdout"].strip() == "password=[redacted]"
    assert engine.calls[-1] == ["--context", "local", "logs", "--tail", "7", B]
    assert ref("pin", "image:" + IMAGE)["image_tags"] == ["example:1"]
    assert ref("select", "--type", "image")["items"][0]["id"] == IMAGE
    db = sqlite3.connect(isolated_home / "store/refshell.sqlite3")
    dump = "".join(db.iterdump())
    db.close()
    assert "SECRET123" not in dump and engine.host not in dump


def test_recreation_and_context_change(ref, engine):
    ref("pin", "container:dev-db", "--as", "db")
    engine.context = "other"
    assert ref("logs", "@db", status=3) == "stale_context"
    engine.context = "local"
    engine.engine = "replaced"
    assert ref("inspect", "@db", status=3) == "stale_context"
    engine.engine = "1234-5678"
    engine.items = {"e" * 64: "dev-db"}
    assert ref("restart", "@db", "--dry-run", status=3) == "docker_missing"
    assert ref("list")["items"][0]["status"] == "stale"
    assert not engine.restarts()


def test_group_restart(ref, engine, monkeypatch, capsys):
    matches = ref("select", "--type", "container", "--name", "dev-*", "--save", "dev")
    assert [r["id"] for r in matches["items"]] == [A, B]
    ref("group", "create", "team", "--from", "@dev", "--from", "@dev")
    preview = ref("restart", "@team", "--dry-run")
    assert preview["items"][0]["argv"] == ["docker", "--context", "local", "restart", A]
    assert ref("restart", "@team", status=5) == "approval_refused"
    assert not engine.restarts()
    monkeypatch.setattr(sys, "argv", ["ref", "restart", "@team"])
    stream = io.StringIO("yes\n")
    monkeypatch.setattr(stream, "isatty", lambda: True)
    monkeypatch.setattr(sys, "stdin", stream)
    monkeypatch.setattr(sys.stderr, "isatty", lambda: True)
    assert cli.main() == 0
    preview = capsys.readouterr().err
    assert A in preview and B in preview
    assert engine.restarts() == [A, B]
    assert ref("show", "@team[0].id") == {"value": A}


def test_preflight_and_partial_failure(engine, ref):
    ref("select", "--type", "container", "--save", "dev")
    engine.items.pop(B)
    assert ref("restart", "@dev", "--dry-run", status=6) == "partial_result"
    assert not engine.restarts()
    engine.items[B] = "dev-worker"

    def change_context(rows):
        engine.context = "changed"
        return True

    service = References(load_settings())
    with pytest.raises(PartialResult):
        restart(service, "@dev", False, change_context)
    assert not engine.restarts()
    engine.context = "local"
    engine.fail_restart = B
    with pytest.raises(PartialResult) as err:
        restart(service, "@dev", False, lambda rows: True)
    assert [r["status"] for r in err.value.data["items"]] == ["acknowledged", "failed"]
    assert engine.restarts() == [A, B]


def test_docker_errors(engine, ref):
    engine.host = "ssh://other"
    assert ref("pin", "container:dev-db", status=5) == "remote_context"
    assert len(engine.calls) == 2
    engine.host = "npipe:////./pipe/docker_engine"
    engine.error = "permission denied"
    assert ref("capture", "--", "docker", "ps", status=4) == "docker_denied"
    engine.error = "daemon unavailable"
    assert ref("pin", "image:" + IMAGE, status=4) == "docker_unavailable"
    engine.error = ""
    engine.items[B] = "dev-db"
    assert ref("pin", "container:dev-db", status=3) == "docker_ambiguous"
    engine.fail_ps = True
    assert ref("capture", "@bad", "--", "docker", "ps", status=8) == "child_failed"
    assert ref("show", "@bad.exit_code") == {"value": 8}
    assert ref("pin", "container:--all", status=2) == "invalid_container"
    assert ref("pin", "image:latest", status=2) == "invalid_image"


@pytest.mark.parametrize("step", ["ps", "container"])
def test_docker_capture_timeout(ref, engine, monkeypatch, step):
    def timeout(tool, args, limit):
        if args[2:3] == [step]:
            raise launch.TimedOut(launch.Result(6, A, "private daemon error", False))
        return engine.run(tool, args, limit)

    monkeypatch.setattr(launch, "run", timeout)
    assert ref("capture", "@slow", "--", "docker", "ps", "-a", status=6) == "timeout"
    saved = ref("inspect", "@slow")
    assert saved["timed_out"] and saved["aliases"] == ["@1", "@slow"]
    assert saved["stdout"] == "" and "private" not in saved["stderr"]
    assert "rows" not in saved


def test_missing_docker(ref, tmp_path):
    assert ref("pin", "container:db", status=4) == "missing_tool"
    ref("pin", tmp_path)
    assert ref("logs", "@1", status=2) == "expected_container"
    assert ref("restart", "@1", status=2) == "incompatible_members"


def test_follow_image_and_enrich(ref, engine):
    ref("pin", "container:dev-db", "--as", "db")
    result = ref("follow", "@db", "--to", "image", "--save", "@image")
    assert result["items"][0]["id"] == IMAGE
    assert ref("show", "@image.id")["value"] == IMAGE
    data = ref("enrich", "@db", "--with", "docker.image,docker.status,docker.ports")
    fields = data["items"][0]["enrichments"]
    assert fields["docker.image"]["value"]["id"] == IMAGE
    assert fields["docker.ports"]["value"][0]["host_port"] == 15432
    assert ref("show", "@db")["enrichments"]["docker.status"]["value"] == "running"
    engine.engine = "different"
    assert ref("follow", "@db", "--to", "image", status=3) == "stale_context"


def test_follow_endpoint_docker(ref, engine, monkeypatch):
    monkeypatch.setattr("refshell.adapters.process.owners", lambda item: ([], []))
    ref("pin", "endpoint:tcp://127.0.0.1:15432", "--as", "bound")
    result = ref("follow", "@bound", "--to", "owner", "--save", "owners")
    assert [row["id"] for row in result["items"]] == [A, B]
    assert result["mapping"][0]["evidence"] == ["docker.published_port"] * 2
    ref("pin", "endpoint:udp://127.0.0.1:15432", "--as", "udp")
    assert ref("follow", "@udp", "--to", "owner", status=6) == "partial_result"
