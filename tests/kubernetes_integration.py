"""Explicit integration test with real kubectl, temporary kubeconfig and a loopback API."""

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

import pytest


def test_kubectl_projection(tmp_path, monkeypatch, ref):
    path = os.getenv("REFSHELL_TEST_KUBECTL")
    if not path:
        pytest.skip("Set REFSHELL_TEST_KUBECTL to the absolute kubectl executable path.")
    tool = Path(path)
    assert tool.is_absolute() and tool.is_file() and tool.stem == "kubectl"
    monkeypatch.setenv("PATH", str(tool.parent))
    for key in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(key, str(tmp_path))
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    config = tmp_path / "fixture.json"
    monkeypatch.setenv("KUBECONFIG", str(config))
    pod = {
        "kind": "Pod",
        "apiVersion": "v1",
        "metadata": {"namespace": "default", "name": "web", "uid": "fixture-1"},
        "spec": {
            "containers": [
                {
                    "name": "web",
                    "image": "web:1",
                    "env": [{"name": "TEST", "value": "private-fixture"}],
                }
            ]
        },
        "status": {"phase": "Running", "conditions": [{"type": "Ready", "status": "False"}]},
    }
    base = "/api/v1/namespaces/default/pods"
    resources = {
        "/api": {"kind": "APIVersions", "versions": ["v1"]},
        "/apis": {"kind": "APIGroupList", "groups": []},
        "/api/v1": {
            "kind": "APIResourceList",
            "groupVersion": "v1",
            "resources": [
                {
                    "name": "pods",
                    "singularName": "pod",
                    "kind": "Pod",
                    "namespaced": True,
                    "verbs": ["get", "list"],
                }
            ],
        },
        base: {"kind": "PodList", "apiVersion": "v1", "items": [pod]},
        base + "/web": pod,
    }
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            # Requests are recorded below, separate from the CLI's stderr.
            return

        def do_GET(self):
            route = urlsplit(self.path).path
            requests.append(route)
            payload = json.dumps(resources.get(route, {})).encode()
            self.send_response(200 if route in resources else 404)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        endpoint = f"http://127.0.0.1:{server.server_port}"
        config.write_text(
            json.dumps(
                {
                    "kind": "Config",
                    "apiVersion": "v1",
                    "current-context": "sandbox",
                    "clusters": [{"name": "local", "cluster": {"server": endpoint}}],
                    "contexts": [
                        {"name": "sandbox", "context": {"cluster": "local", "user": "test"}}
                    ],
                    "users": [{"name": "test", "user": {}}],
                }
            ),
            encoding="utf-8",
        )
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            result = ref("pin", "k8s:pod:web", "--as", "web")
            assert result["ready"] == "false" and result["namespace"] == "default"
            assert result["images"] == ["web:1"] and result["init_images"] == []
            assert "private-fixture" not in str(result) and endpoint not in str(result)
            assert ref("select", "--type", "pod")["items"] == [result]
            assert ref("show", "@web.uid")["value"] == "fixture-1"
            resources[base]["items"] = []
            assert ref("select", "--type", "pod")["items"] == []
            assert base in requests and base + "/web" in requests
            assert set(requests) <= set(resources)
        finally:
            server.shutdown()
            thread.join()
