"""Tests for the Kubernetes demo pod's self-report (app/podinfo.py)."""

from __future__ import annotations

import io
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from app import podinfo


@pytest.fixture
def outside_cluster(monkeypatch):
    for name in ("KUBERNETES_SERVICE_HOST", "KUBERNETES_SERVICE_PORT", "POD_NAME", "DEMO_IMAGE"):
        monkeypatch.delenv(name, raising=False)


def test_collect_outside_kubernetes(outside_cluster, monkeypatch):
    monkeypatch.setenv("APP_GIT_SHA", "abc123")
    report = podinfo.collect()
    assert report["runtime"]["running_in_kubernetes"] is False
    assert report["runtime"]["kubernetes_api"] is None
    assert report["image"]["git_sha"] == "abc123"
    assert report["served_by"]["pod"]  # falls back to the hostname
    assert "kubernetes_view" not in report


def test_collect_reads_downward_api(monkeypatch, tmp_path):
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.96.0.1")
    monkeypatch.setenv("KUBERNETES_SERVICE_PORT", "443")
    monkeypatch.setenv("POD_NAME", "pipeline-demo-abc")
    monkeypatch.setenv("POD_NAMESPACE", "pipeline-demo")
    monkeypatch.setenv("NODE_NAME", "minikube")
    monkeypatch.setenv("DEMO_IMAGE", "pipeline-dashboard-backend:local")
    monkeypatch.setattr(podinfo, "kubernetes_api_pods", lambda sel: {"reachable": False, "selector": sel})
    report = podinfo.collect()
    assert report["served_by"] | {"pod": "pipeline-demo-abc", "node": "minikube"} == report["served_by"]
    assert report["runtime"]["running_in_kubernetes"] is True
    assert report["runtime"]["kubernetes_api"] == "10.96.0.1:443"
    assert report["image"]["name"] == "pipeline-dashboard-backend:local"
    assert report["kubernetes_view"]["selector"] == "app.kubernetes.io/name=pipeline-demo"


def test_api_without_credentials(outside_cluster, tmp_path):
    assert podinfo.kubernetes_api_pods("a=b", sa_dir=tmp_path)["reachable"] is False


class _FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _service_account(tmp_path):
    (tmp_path / "token").write_text("t0ken")
    (tmp_path / "namespace").write_text("pipeline-demo")
    return tmp_path


def test_api_lists_pods(monkeypatch, tmp_path):
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.96.0.1")
    seen = {}
    body = {
        "items": [
            {
                "metadata": {"name": "pod-b", "creationTimestamp": "2026-12-09T10:00:05Z", "deletionTimestamp": "x"},
                "spec": {"nodeName": "minikube"},
                "status": {"phase": "Running", "podIP": "10.0.0.6", "containerStatuses": [{"ready": False}]},
            },
            {
                "metadata": {"name": "pod-a", "creationTimestamp": "2026-12-09T10:00:00Z"},
                "spec": {"nodeName": "minikube"},
                "status": {
                    "phase": "Running",
                    "podIP": "10.0.0.5",
                    "containerStatuses": [{"ready": True, "restartCount": 1}],
                },
            },
        ]
    }

    def fake_urlopen(request, timeout, context):
        seen["url"] = request.full_url
        seen["auth"] = request.headers["Authorization"]
        return _FakeResponse(json.dumps(body).encode())

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    view = podinfo.kubernetes_api_pods("app=demo", sa_dir=_service_account(tmp_path))
    assert view["reachable"] is True
    assert seen["url"].startswith("https://10.96.0.1:443/api/v1/namespaces/pipeline-demo/pods?labelSelector=app%3Ddemo")
    assert seen["auth"] == "Bearer t0ken"
    assert [p["name"] for p in view["pods"]] == ["pod-a", "pod-b"]
    assert view["pods"][0] | {"ready": True, "restarts": 1} == view["pods"][0]
    assert view["pods"][1]["terminating"] is True


def test_api_error_is_reported(monkeypatch, tmp_path):
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.96.0.1")

    def boom(*args, **kwargs):
        raise urllib.error.URLError("refused")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    view = podinfo.kubernetes_api_pods("app=demo", sa_dir=_service_account(tmp_path))
    assert view["reachable"] is False
    assert "refused" in view["reason"]


def test_http_server(outside_cluster):
    server = ThreadingHTTPServer(("127.0.0.1", 0), podinfo.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with urllib.request.urlopen(f"{base}/healthz") as r:
            assert json.loads(r.read()) == {"status": "ok"}
        with urllib.request.urlopen(f"{base}/") as r:
            assert r.headers["Content-Type"] == "application/json"
            first = json.loads(r.read())
        with urllib.request.urlopen(f"{base}/info") as r:
            second = json.loads(r.read())
        assert second["served_by"]["requests_served"] == first["served_by"]["requests_served"] + 1
        with pytest.raises(urllib.error.HTTPError) as missing:
            urllib.request.urlopen(f"{base}/nope")
        assert missing.value.code == 404
    finally:
        server.shutdown()
        server.server_close()


def test_root_filesystem_mode(tmp_path):
    mounts = tmp_path / "mounts"
    mounts.write_text("proc /proc proc rw 0 0\noverlay / overlay ro,relatime 0 0\n")
    assert podinfo._root_fs_read_only(mounts) is True
    mounts.write_text("overlay / overlay rw,relatime 0 0\n")
    assert podinfo._root_fs_read_only(mounts) is False
    assert podinfo._root_fs_read_only(tmp_path / "missing") is None


def test_main_prints_json(outside_cluster, capsys):
    assert podinfo.main([]) == 0
    assert json.loads(capsys.readouterr().out)["runtime"]["running_in_kubernetes"] is False
