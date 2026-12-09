"""Pod self-report for the Kubernetes demo workload (deploy/k8s/demo).

Runs inside the backend image that the pipeline builds, so it proves that the
image produced by Docker is the one Kubernetes is running. Standard library
only: it does not touch the database or the FastAPI app.

    python -m app.podinfo            # print one JSON report and exit
    python -m app.podinfo --serve    # serve the live report on :8080 (/, /healthz)

Pod details come from the Kubernetes Downward API (environment variables set in
the manifest). When a ServiceAccount token is mounted, the report also lists
the pods the Kubernetes API sees for this workload, which is how the demo shows
self-healing: delete a pod and the list changes.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import socket
import ssl
import sys
import threading
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

SA_DIR = Path("/var/run/secrets/kubernetes.io/serviceaccount")
STARTED_AT = datetime.now(UTC)
_requests_served = 0
_lock = threading.Lock()


def _env(name: str) -> str | None:
    value = os.environ.get(name, "").strip()
    return value or None


def _in_container() -> bool:
    if Path("/.dockerenv").exists() or Path("/run/.containerenv").exists():
        return True
    try:
        cgroup = Path("/proc/1/cgroup").read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False
    return any(marker in cgroup for marker in ("docker", "kubepods", "containerd", "cri-o"))


def _root_fs_read_only(mounts: Path = Path("/proc/self/mounts")) -> bool | None:
    """True when / is mounted read-only (readOnlyRootFilesystem), None if unknown."""
    try:
        lines = mounts.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    root = [line.split() for line in lines if len(line.split()) >= 4 and line.split()[1] == "/"]
    return "ro" in root[-1][3].split(",") if root else None


def kubernetes_api_pods(selector: str, sa_dir: Path = SA_DIR, timeout: float = 3.0) -> dict[str, Any]:
    """List pods matching *selector* in this pod's namespace via the Kubernetes API."""
    host, port = _env("KUBERNETES_SERVICE_HOST"), _env("KUBERNETES_SERVICE_PORT") or "443"
    token_file, ca_file, ns_file = sa_dir / "token", sa_dir / "ca.crt", sa_dir / "namespace"
    if not host or not token_file.exists():
        return {"reachable": False, "reason": "no in-cluster ServiceAccount credentials"}
    namespace = ns_file.read_text(encoding="utf-8").strip() if ns_file.exists() else _env("POD_NAMESPACE") or "default"
    query = urllib.parse.urlencode({"labelSelector": selector})
    url = f"https://{host}:{port}/api/v1/namespaces/{namespace}/pods?{query}"
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token_file.read_text().strip()}"})
    context = ssl.create_default_context(cafile=str(ca_file)) if ca_file.exists() else ssl.create_default_context()
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=context) as response:  # noqa: S310 (https only)
            body = json.loads(response.read())
    except Exception as exc:  # report, never crash the demo
        return {"reachable": False, "reason": f"{type(exc).__name__}: {exc}"}
    pods = []
    for item in body.get("items", []):
        meta, status = item.get("metadata", {}), item.get("status", {})
        statuses = status.get("containerStatuses") or []
        pods.append(
            {
                "name": meta.get("name"),
                "phase": status.get("phase"),
                "ready": bool(statuses) and all(s.get("ready") for s in statuses),
                "node": item.get("spec", {}).get("nodeName"),
                "pod_ip": status.get("podIP"),
                "restarts": sum(s.get("restartCount", 0) for s in statuses),
                "created": meta.get("creationTimestamp"),
                "terminating": meta.get("deletionTimestamp") is not None,
            }
        )
    pods.sort(key=lambda p: p["created"] or "")
    return {"reachable": True, "namespace": namespace, "selector": selector, "pods": pods}


def collect(include_api: bool = True) -> dict[str, Any]:
    """Build the report this pod returns."""
    now = datetime.now(UTC)
    in_k8s = _env("KUBERNETES_SERVICE_HOST") is not None
    api = f"{_env('KUBERNETES_SERVICE_HOST')}:{_env('KUBERNETES_SERVICE_PORT')}" if in_k8s else None
    report: dict[str, Any] = {
        "message": "Hello from a pod built by the CI/CD pipeline and scheduled by Kubernetes",
        "generated_at": now.isoformat(timespec="seconds"),
        "served_by": {
            "pod": _env("POD_NAME") or socket.gethostname(),
            "namespace": _env("POD_NAMESPACE"),
            "node": _env("NODE_NAME"),
            "pod_ip": _env("POD_IP"),
            "service_account": _env("POD_SERVICE_ACCOUNT"),
            "started_at": STARTED_AT.isoformat(timespec="seconds"),
            "uptime_seconds": round((now - STARTED_AT).total_seconds(), 1),
            "requests_served": _requests_served,
        },
        "image": {
            "name": _env("DEMO_IMAGE"),
            "git_sha": _env("APP_GIT_SHA"),
            "build_time": _env("APP_BUILD_TIME"),
        },
        "runtime": {
            "running_in_container": _in_container(),
            "running_in_kubernetes": in_k8s,
            "kubernetes_api": api,
            "user_id": os.getuid() if hasattr(os, "getuid") else None,
            "runs_as_root": (os.getuid() == 0) if hasattr(os, "getuid") else None,
            "root_filesystem_read_only": _root_fs_read_only(),
            "cpu_limit_millicores": _env("CPU_LIMIT"),
            "memory_limit_mib": _env("MEMORY_LIMIT"),
            "python": platform.python_version(),
            "os": f"{platform.system()} {platform.release()} ({platform.machine()})",
        },
    }
    if include_api and in_k8s:
        selector = _env("DEMO_SELECTOR") or "app.kubernetes.io/name=pipeline-demo"
        report["kubernetes_view"] = kubernetes_api_pods(selector)
    return report


class Handler(BaseHTTPRequestHandler):
    server_version = "podinfo/1.0"

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, indent=2).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        global _requests_served
        path = self.path.split("?", 1)[0]
        if path == "/healthz":
            self._send(200, {"status": "ok"})
            return
        if path not in ("/", "/info"):
            self._send(404, {"error": "not found", "try": ["/", "/healthz"]})
            return
        with _lock:
            _requests_served += 1
        self._send(200, collect())

    def log_message(self, fmt: str, *args: Any) -> None:  # one JSON line per request
        if not self.path.startswith("/healthz"):
            print(json.dumps({"event": "request", "path": self.path, "client": self.client_address[0]}), flush=True)


def serve(port: int) -> None:
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    start = collect(include_api=False)
    print(json.dumps({"event": "started", "port": port, **start["served_by"], "image": start["image"]}), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:  # pragma: no cover - interactive only
        pass
    finally:
        server.server_close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--serve", action="store_true", help="serve the report over HTTP")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PODINFO_PORT", "8080")))
    args = parser.parse_args(argv)
    if args.serve:  # pragma: no cover - blocking server, exercised by the HTTP test
        serve(args.port)
        return 0
    json.dump(collect(), sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
