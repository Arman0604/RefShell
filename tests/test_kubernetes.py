"""Kubernetes CLI, storage and graph checks without a kubeconfig or external service."""

import json
from datetime import timedelta

import pytest

from refshell.adapters import kubernetes, launch
from refshell.graph import evidence


class Cluster:
    def __init__(self):
        self.config = {
            "context": "lab",
            "namespace": "dev",
            "cluster": "one",
            "server": "https://internal.test",
        }
        self.pods = {
            name: dict(
                name=name,
                uid=f"id-{name}",
                phase="Running",
                ready="False",
                images=["web:1"],
                init_images=["setup:2"],
            )
            for name in ("web-b", "web-a")
        }
        self.calls = []
        self.failure = None
        self.change = False

    def run(self, tool, args, timeout):
        self.calls.append(args)
        assert timeout == 12 and args[-2] == "-o"
        assert args[-1].startswith("go-template=")
        assert not any(s in args[-1] for s in (".env", ".secret", ".labels", ".users"))
        if args[0] == "config":
            assert args[:-2] == ["config", "view", "--minify"]
            return launch.Result(0, json.dumps(self.config), "", False)
        assert args[:3] == ["--context", self.config["context"], "--namespace"]
        assert args[4:7] == ["--request-timeout=8s", "get", "pods"]
        if self.change:
            self.config["context"] = "new"
        if self.failure:
            return self.failure
        names = args[7:-2]
        assert len(names) <= 1
        if names and names[0] not in self.pods:
            return launch.Result(1, "", "Error from server (NotFound): hidden", False)
        rows = [{"namespace": args[3], **self.pods[name]} for name in names or self.pods]
        return launch.Result(0, json.dumps(rows[0] if names else rows), "", False)


@pytest.fixture
def cluster(monkeypatch):
    fake = Cluster()
    monkeypatch.setattr(kubernetes.fs, "program", lambda name: object())
    monkeypatch.setattr(launch, "run", fake.run)
    return fake


def test_live_selection_and_fixed_identity(ref, cluster, isolated_home):
    listing = ref("select", "--type", "pod", "--namespace", "test")["items"]
    assert [i["name"] for i in listing] == ["web-a", "web-b"]
    assert all(i["namespace"] == "test" and not i["aliases"] for i in listing)
    assert ref("list")["items"] == []
    pin = ref("pin", "k8s:pod:web-a", "--as", "web")
    assert pin["namespace"] == "dev" and pin["context"] == "lab"
    assert pin["ready"] == "false" and pin["phase"] == "Running"
    assert "restart" not in pin["capabilities"] and "logs" not in pin["capabilities"]
    assert ref("show", "@web.uid")["value"] == "id-web-a"
    assert ref("show", "@web")["resource_id"] == pin["resource_id"]
    assert ref("select", "--type", "pod", "--name", "web")["items"] == [pin]
    other = ref("pin", "k8s:pod:test/web-a")
    assert other["resource_id"] != pin["resource_id"]
    cluster.pods["web-a"]["ready"] = "True"
    cluster.config["namespace"] = "other"
    updated = ref("inspect", "@web")
    assert updated["ready"] == "true" and updated["namespace"] == "dev"
    cluster.pods["web-a"]["uid"] = "new-id"
    assert ref("show", "@web.name", status=3) == "stale_reference"
    replacement = ref("pin", "k8s:pod:dev/web-a")
    assert replacement["resource_id"] != pin["resource_id"]
    assert ref("inspect", "@web", status=3) == "stale_reference"
    del cluster.pods["web-a"]
    assert ref("inspect", "@web", status=3) == "pod_missing"
    assert b"internal.test" not in (isolated_home / "store" / "refshell.sqlite3").read_bytes()


def test_snapshots_and_metadata_do_not_poll(ref, cluster):
    result = ref("select", "--type", "pod", "--name", "web-*", "--save", "pods")
    assert result["collection"]["count"] == 2
    assert ref("show", "@pods[0].name")["value"] == "web-a"
    assert ref("pin", "@pods[0]", "--as", "api")["uid"] == "id-web-a"
    cluster.calls.clear()
    ref("tag", "@api", "#demo")
    assert ref("find", "--tag", "#demo")["items"][0]["status"] == "stored"
    assert ref("inspect", "@pods")["items"][0]["status"] == "stored"
    assert ref("select", "--type", "pod", "--from", "@pods")["items"][1]["name"] == "web-b"
    ref("list")
    ref("select")
    ref("doctor")
    assert ref("restart", "@api", "--dry-run", status=2) == "incompatible_members"
    assert ref("logs", "@api", status=2) == "expected_container"
    assert not cluster.calls


@pytest.mark.parametrize(
    ("key", "value"), [("context", "new"), ("server", "https://different.test"), ("cluster", "new")]
)
def test_context_drift_blocks_remote_read(ref, cluster, key, value):
    ref("pin", "k8s:pod:web-a", "--as", "api")
    cluster.config[key] = value
    cluster.calls.clear()
    assert ref("inspect", "@api", status=3) == "stale_context"
    assert len(cluster.calls) == 1 and cluster.calls[0][0] == "config"


def test_context_race_and_invalid_rows_are_atomic(ref, cluster):
    cluster.change = True
    assert ref("pin", "k8s:pod:web-a", status=3) == "stale_context"
    cluster.change = False
    for field, value in (
        ("namespace", "wrong"),
        ("name", "web-b"),
        ("uid", "id-web-b"),
        ("images", ["bad\nimage"]),
        ("ready", "maybe"),
    ):
        original = cluster.pods["web-a"]
        cluster.pods["web-a"] = {**original, field: value}
        assert ref("select", "--type", "pod", "--save", "pods", status=4) == "kubernetes_response"
        cluster.pods["web-a"] = original
    assert ref("list")["items"] == []


@pytest.mark.parametrize(
    ("args", "error"),
    [
        (["pin", "k8s:pod:--help"], "invalid_pod"),
        (["pin", "k8s:pod:dev/a..b"], "invalid_pod"),
        (["pin", "k8s:pod:x;echo test"], "invalid_pod"),
        (["pin", "k8s:pod:dev/../web"], "invalid_namespace"),
        (["select", "--type", "pod", "--namespace=-A"], "invalid_namespace"),
        (["select", "--type", "file", "--namespace", "dev"], "invalid_namespace"),
    ],
)
def test_bad_input_before_launcher(ref, cluster, args, error):
    assert ref(*args, status=2) == error
    assert not cluster.calls


@pytest.mark.parametrize(
    ("failure", "code", "status"),
    [
        (launch.Result(1, "", "Forbidden private-fixture", False), "kubernetes_denied", 4),
        (launch.Result(1, "", "unreachable private-fixture", False), "kubernetes_unavailable", 4),
        (launch.Result(0, "[]", "", True), "kubernetes_limit", 6),
        (launch.Result(0, "[", "", False), "kubernetes_response", 4),
        (launch.Result(0, json.dumps([{}] * 1001), "", False), "kubernetes_limit", 6),
    ],
)
def test_bad_responses(ref, cluster, failure, code, status):
    cluster.failure = failure
    assert ref("select", "--type", "pod", "--save", "pods", status=status) == code
    assert ref("list")["items"] == []


def test_missing_tool(ref):
    assert ref("select", "--type", "pod", status=4) == "missing_tool"


def test_graph_limit_before_read(ref, cluster, tmp_path):
    template = cluster.pods["web-a"]
    cluster.pods = {f"web-{i}": {**template, "uid": str(i), "name": f"web-{i}"} for i in range(21)}
    ref("select", "--type", "pod", "--save", "many")
    cluster.calls.clear()
    assert (
        ref("graph", "discover", "--project", tmp_path, "--no-runtime", "--pod", "@many", status=6)
        == "kubernetes_limit"
    )
    assert not cluster.calls


def test_pod_graph_is_explicit_scoped_and_atomic(ref, cluster, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    scan = ["graph", "discover", "--no-runtime"]
    ref(*scan)
    assert not cluster.calls
    ref("select", "--type", "pod", "--save", "pods")
    ref("pin", "@pods[0]", "--as", "api")
    graph = ref(*scan, "--pod", "@pods", "--pod", "@api")
    pods = [node for node in graph["nodes"] if node["kind"] == "pod"]
    assert len(pods) == 2
    assert all(not e["operational"] for e in graph["edges"] if e["relation"] == "includes")
    cluster.calls.clear()
    items = ref("dependencies", "@api")["items"]
    assert {r["label"] for r in items} == {"web:1", "setup:2"}
    assert all(i["certainty"] == "declared" and i["kind"] == "pod_image" for i in items)
    assert {i["steps"][0]["evidence"][0]["locator"] for i in items} == {
        "spec.containers[0].image",
        "spec.initContainers[0].image",
    }
    image = items[0]["aliases"][0]
    assert ref("dependents", image)["count"] == 2
    assert ref(*scan, "--pod", image, status=2) == "expected_pod"
    assert not cluster.calls
    cluster.pods["web-b"]["uid"] = "replacement"
    assert ref(*scan, "--pod", "@pods", status=3) == "stale_reference"
    assert ref("graph", "show") == graph
    later = evidence.now() + timedelta(minutes=6)
    monkeypatch.setattr(evidence, "now", lambda: later)
    assert ref("dependencies", "@api")["count"] == 0
    assert ref("dependents", image)["count"] == 0
    assert ref("graph", "show")["edges"][0]["status"] == "stale"


def test_natural_provider_requests(cluster, tmp_path, monkeypatch):
    from refshell.adapters import filesystem as fs
    from refshell.console import Output
    from refshell.core.config import load_settings
    from refshell.core.references import References
    from refshell.interactive.dispatch import dispatch
    from refshell.interactive.session import State

    state = State(fs.local(tmp_path))
    refs = References(load_settings())
    monkeypatch.setattr(Output, "interactive", lambda *_: True)
    reviewed = []
    monkeypatch.setattr(
        Output, "confirm_files", lambda self, q, lines: reviewed.append(lines) is None
    )
    assert dispatch("save Kubernetes pod web-a in namespace test as frontend", state, refs) == 0
    assert refs.store.alias_target("frontend")
    assert dispatch("inspect pod @frontend", state, refs) == 0
    assert len(reviewed) == 2
