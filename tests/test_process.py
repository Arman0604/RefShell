import os
import socket
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import psutil
import pytest

from refshell.adapters import process


def test_own_fixture_process(ref):
    row = ref("pin", f"process:{os.getpid()}", "--as", "runner")
    assert row["kind"] == "process"
    assert row["pid"] == os.getpid()
    assert row["create_time"] > 0
    assert row["coverage"] in ("partial", "observed")
    assert ref("show", "@runner.pid")["value"] == os.getpid()
    assert ref("select", "--type", "process")["items"][0]["resource_id"] == row["resource_id"]


def test_pid_reuse_and_access(ref, monkeypatch):
    proc = Mock(pid=834)
    proc.name.return_value = "fixture"
    proc.exe.return_value = sys.executable
    proc.create_time.return_value = 9.5
    proc.cwd.side_effect = psutil.AccessDenied(834)
    proc.net_connections.return_value = [
        SimpleNamespace(type=kind, laddr=("127.0.0.1", 8000), raddr=(), status="LISTEN")
        for kind in (socket.SOCK_STREAM, socket.SOCK_DGRAM)
    ]
    factory = Mock(return_value=proc)
    monkeypatch.setattr(process.psutil, "Process", factory)
    data = ref("pin", "process:834")
    assert data["coverage"] == "partial" and data["unavailable"] == ["cwd"]
    assert [e["protocol"] for e in data["endpoints"]] == ["tcp", "udp"]
    proc.net_connections.side_effect = psutil.AccessDenied(834)
    assert "endpoints" in ref("inspect", "@1")["unavailable"]
    proc.create_time.return_value = 10.5
    assert ref("inspect", "@1", status=3) == "stale_reference"
    factory.side_effect = psutil.AccessDenied(834)
    assert ref("pin", "process:834", status=4) == "process_denied"
    factory.side_effect = psutil.NoSuchProcess(834)
    assert ref("pin", "process:834", status=3) == "stale_reference"


@pytest.mark.parametrize("pid", ["-1", "0", "invalid", "99999999999"])
def test_invalid_pid(ref, pid):
    assert ref("pin", "process:" + pid, status=2) == "invalid_pid"


def test_follow_local_owner_and_executable(ref, monkeypatch):
    proc = Mock(pid=834)
    proc.name.return_value = "fixture"
    proc.exe.return_value = sys.executable
    proc.cwd.return_value = "unrelated"
    proc.create_time.return_value = 9.5
    connection = SimpleNamespace(
        pid=834, type=socket.SOCK_STREAM, laddr=("0.0.0.0", 8000), raddr=(), status="LISTEN"
    )
    proc.net_connections.return_value = [connection]
    monkeypatch.setattr(process.psutil, "Process", lambda pid: proc)
    monkeypatch.setattr(process.psutil, "net_connections", lambda kind: [connection])
    ref("pin", "endpoint:tcp://127.0.0.1:8000", "--as", "web")
    ref("follow", "@web", "--to", "owner", "--save", "owners")
    assert ref("show", "@owners[0].pid")["value"] == 834
    ref("follow", "@owners[0]", "--to", "executable", "--save", "tool")
    assert os.path.samefile(ref("show", "@tool.path")["value"], sys.executable)
    proc.exe.side_effect = psutil.AccessDenied(834)
    assert ref("follow", "@owners[0]", "--to", "executable", status=4) == "process_denied"
    monkeypatch.setattr(process, "_host", lambda: "other")
    assert ref("follow", "@web", "--to", "owner", status=3) == "stale_reference"
    assert ref("pin", "endpoint:tcp://example.org:443", status=2) == "invalid_endpoint"
