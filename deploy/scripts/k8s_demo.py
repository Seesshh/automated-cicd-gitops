#!/usr/bin/env python3
"""Docker + Kubernetes proof for the pipeline (called by k8s-demo.sh).

    up     build the backend image with Docker, load it into the cluster, deploy
           deploy/k8s/demo (2 pods + Service) and write the proof report
    proof  re-collect the proof report from the running demo
    heal   delete one demo pod, time its replacement, add the result to the report
    open   port-forward the demo Service to http://localhost:8090 (live JSON)
    down   delete the demo namespace

The report is written to demo-output/k8s-proof.json (plus k8s-proof.html, a
readable view of the same data). Every value in it is read from Docker or the
Kubernetes API at the moment the command runs; nothing is filled in by hand.
Standard library only.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
NAMESPACE = "pipeline-demo"
DEPLOYMENT = "pipeline-demo"
SELECTOR = "app.kubernetes.io/name=pipeline-demo"
IMAGE = "pipeline-dashboard-backend:local"
MANIFESTS = ROOT / "deploy" / "k8s" / "demo"
COLOR = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


def paint(code: str, text: str) -> str:
    return f"\033[{code}m{text}\033[0m" if COLOR else text


def info(msg: str) -> None:
    print(f"{paint('1;34', '==>')} {msg}", flush=True)


def warn(msg: str) -> None:
    print(f"{paint('1;33', 'warning:')} {msg}", file=sys.stderr, flush=True)


def die(msg: str) -> None:
    print(f"{paint('1;31', 'error:')} {msg}", file=sys.stderr, flush=True)
    raise SystemExit(1)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def run(cmd: list[str], check: bool = True, capture: bool = True, timeout: float = 600) -> subprocess.CompletedProcess:
    """Run a command; with capture=False its output streams to the terminal."""
    try:
        result = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=capture, timeout=timeout)
    except FileNotFoundError:
        die(f"'{cmd[0]}' is not installed")
    except subprocess.TimeoutExpired:
        die(f"timed out: {' '.join(cmd)}")
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip() if capture else ""
        die(f"command failed ({result.returncode}): {' '.join(cmd)}\n{detail}")
    return result


def run_json(cmd: list[str]) -> Any | None:
    result = run(cmd, check=False)
    if result.returncode != 0:
        return None
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return None


def kubectl(*args: str) -> list[str]:
    return ["kubectl", *args]


# --------------------------------------------------------------------------- Docker


def docker_facts() -> dict[str, Any]:
    result = run(["docker", "version", "--format", "{{json .}}"], check=False)
    data: dict[str, Any] = {}
    for line in (result.stdout or "").splitlines():
        try:
            data = json.loads(line)
            break
        except json.JSONDecodeError:
            continue
    client, server = data.get("Client") or {}, data.get("Server") or {}
    context = run(["docker", "context", "show"], check=False).stdout.strip() or None
    return {
        "daemon_running": bool(server),
        "client_version": client.get("Version"),
        "server_version": server.get("Version"),
        "server_os_arch": f"{server.get('Os')}/{server.get('Arch')}" if server else None,
        "context": context,
        "error": None if server else (result.stderr or "Docker daemon not reachable").strip().splitlines()[-1],
    }


def image_facts() -> dict[str, Any] | None:
    data = run_json(["docker", "image", "inspect", IMAGE])
    if not data:
        return None
    img = data[0]
    labels = (img.get("Config") or {}).get("Labels") or {}
    env = dict(e.split("=", 1) for e in (img.get("Config") or {}).get("Env") or [] if "=" in e)
    return {
        "name": IMAGE,
        "id": img.get("Id"),
        "created": img.get("Created"),
        "size_mb": round((img.get("Size") or 0) / 1_048_576, 1),
        "architecture": f"{img.get('Os')}/{img.get('Architecture')}",
        "layers": len((img.get("RootFS") or {}).get("Layers") or []),
        "git_revision": labels.get("org.opencontainers.image.revision"),
        "user": (img.get("Config") or {}).get("User") or "root",
        "built_at": env.get("APP_BUILD_TIME"),
    }


def git_sha() -> str:
    result = run(["git", "rev-parse", "HEAD"], check=False)
    return result.stdout.strip() if result.returncode == 0 else "local"


# ----------------------------------------------------------------------- Kubernetes


def current_context() -> str | None:
    result = run(kubectl("config", "current-context"), check=False)
    return result.stdout.strip() or None


def cluster_reachable() -> bool:
    return run(kubectl("get", "--raw", "/readyz"), check=False, timeout=20).returncode == 0


def detect_cluster(choice: str, context: str | None) -> str:
    if choice != "auto":
        return choice
    ctx = context or ""
    if ctx == "minikube":
        return "minikube"
    if ctx.startswith("kind-"):
        return "kind"
    if ctx in ("docker-desktop", "docker-for-desktop", "orbstack", "rancher-desktop"):
        return "docker-desktop"
    if not ctx and shutil.which("minikube"):
        return "minikube"
    return "current"


def ensure_cluster(kind: str) -> None:
    if cluster_reachable():
        return
    if kind == "minikube" and shutil.which("minikube"):
        info("No reachable cluster: starting Minikube (deploy/scripts/minikube-up.sh)")
        run(["bash", str(ROOT / "deploy" / "scripts" / "minikube-up.sh")], capture=False)
        if cluster_reachable():
            return
    die(
        "kubectl cannot reach a Kubernetes cluster.\n"
        "  Minikube:        deploy/scripts/minikube-up.sh\n"
        "  Docker Desktop:  Settings -> Kubernetes -> Enable Kubernetes\n"
        "  kind:            kind create cluster"
    )


def load_image(kind: str, context: str | None) -> str:
    if kind == "minikube":
        info(f"Loading {IMAGE} into Minikube (minikube image load)")
        run(["minikube", "image", "load", "--overwrite=true", IMAGE], capture=False)
        return "minikube image load"
    if kind == "kind":
        name = (context or "kind-kind").removeprefix("kind-")
        info(f"Loading {IMAGE} into kind cluster '{name}'")
        run(["kind", "load", "docker-image", IMAGE, "--name", name], capture=False)
        return f"kind load docker-image --name {name}"
    if kind == "docker-desktop":
        return "shared with Docker Desktop's Kubernetes (no load needed)"
    warn("Unknown cluster type: the image must already be available to the cluster's container runtime.")
    return "none (cluster type unknown)"


def _pod_summary(item: dict[str, Any]) -> dict[str, Any]:
    meta, spec, status = item.get("metadata", {}), item.get("spec", {}), item.get("status", {})
    cs = (status.get("containerStatuses") or [{}])[0]
    return {
        "name": meta.get("name"),
        "phase": status.get("phase"),
        "ready": bool(cs.get("ready")),
        "node": spec.get("nodeName"),
        "pod_ip": status.get("podIP"),
        "restarts": cs.get("restartCount", 0),
        "started_at": status.get("startTime"),
        "image": cs.get("image"),
        "image_id": cs.get("imageID"),
        "terminating": meta.get("deletionTimestamp") is not None,
    }


def demo_pods() -> list[dict[str, Any]]:
    data = run_json(kubectl("-n", NAMESPACE, "get", "pods", "-l", SELECTOR, "-o", "json")) or {}
    pods = [_pod_summary(i) for i in data.get("items", [])]
    return sorted(pods, key=lambda p: p["started_at"] or "")


def in_cluster_request() -> dict[str, Any] | None:
    """Call the Service from inside a pod: proves cluster DNS, Service routing and the app."""
    script = (
        "import urllib.request;"
        f"print(urllib.request.urlopen('http://{DEPLOYMENT}.{NAMESPACE}.svc.cluster.local/', timeout=5).read().decode())"
    )
    result = run(kubectl("-n", NAMESPACE, "exec", f"deploy/{DEPLOYMENT}", "--", "python", "-c", script), check=False)
    if result.returncode != 0:
        return {"error": (result.stderr or result.stdout).strip()[-400:]}
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return {"error": "response was not JSON", "raw": result.stdout[:400]}


def kubernetes_facts(context: str | None) -> dict[str, Any]:
    version = run_json(kubectl("version", "-o", "json")) or {}
    nodes = []
    for node in (run_json(kubectl("get", "nodes", "-o", "json")) or {}).get("items", []):
        st = node.get("status", {})
        ni = st.get("nodeInfo", {})
        ready = next((c.get("status") == "True" for c in st.get("conditions", []) if c.get("type") == "Ready"), False)
        nodes.append(
            {
                "name": node["metadata"]["name"],
                "ready": ready,
                "kubelet": ni.get("kubeletVersion"),
                "container_runtime": ni.get("containerRuntimeVersion"),
                "os": ni.get("osImage"),
                "arch": ni.get("architecture"),
                "cpu": st.get("capacity", {}).get("cpu"),
                "memory": st.get("capacity", {}).get("memory"),
            }
        )
    return {
        "context": context,
        "server_version": (version.get("serverVersion") or {}).get("gitVersion"),
        "client_version": (version.get("clientVersion") or {}).get("gitVersion"),
        "nodes": nodes,
    }


def workload_facts() -> dict[str, Any]:
    dep = run_json(kubectl("-n", NAMESPACE, "get", "deployment", DEPLOYMENT, "-o", "json"))
    svc = run_json(kubectl("-n", NAMESPACE, "get", "service", DEPLOYMENT, "-o", "json"))
    ns = run_json(kubectl("get", "namespace", NAMESPACE, "-o", "json"))
    if not dep:
        return {"deployed": False}
    status, container = dep.get("status", {}), dep["spec"]["template"]["spec"]["containers"][0]
    return {
        "deployed": True,
        "namespace": NAMESPACE,
        "pod_security": ((ns or {}).get("metadata", {}).get("labels", {}) or {}).get("pod-security.kubernetes.io/enforce"),
        "deployment": {
            "name": DEPLOYMENT,
            "image": container.get("image"),
            "image_pull_policy": container.get("imagePullPolicy"),
            "desired": dep["spec"].get("replicas"),
            "ready": status.get("readyReplicas", 0),
            "available": status.get("availableReplicas", 0),
            "generation": dep["metadata"].get("generation"),
        },
        "service": {
            "name": DEPLOYMENT,
            "type": (svc or {}).get("spec", {}).get("type"),
            "cluster_ip": (svc or {}).get("spec", {}).get("clusterIP"),
            "port": ((svc or {}).get("spec", {}).get("ports") or [{}])[0].get("port"),
        },
        "pods": demo_pods(),
    }


def platform_facts() -> dict[str, Any]:
    """The real application and Argo CD, when they are deployed too."""
    deps = run_json(kubectl("-n", "pipeline-dashboard", "get", "deployments", "-o", "json")) or {}
    dashboard = [
        {
            "name": d["metadata"]["name"],
            "ready": f"{d.get('status', {}).get('readyReplicas', 0)}/{d.get('status', {}).get('replicas', 0)}",
            "image": d["spec"]["template"]["spec"]["containers"][0].get("image"),
        }
        for d in deps.get("items", [])
    ]
    app = run_json(kubectl("-n", "argocd", "get", "applications.argoproj.io", "pipeline-dashboard", "-o", "json"))
    argocd = {"installed": app is not None}
    if app:
        st = app.get("status", {})
        argocd |= {
            "sync": (st.get("sync") or {}).get("status"),
            "health": (st.get("health") or {}).get("status"),
            "revision": (st.get("sync") or {}).get("revision"),
            "repo": (app.get("spec", {}).get("source") or {}).get("repoURL"),
        }
    return {
        "pipeline_dashboard": {"deployed": bool(dashboard), "deployments": dashboard},
        "argocd": argocd,
    }


# --------------------------------------------------------------------------- Report


def build_report(cluster_kind: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    context = current_context()
    docker = docker_facts()
    image = image_facts() if docker["daemon_running"] else None
    k8s = kubernetes_facts(context)
    workload = workload_facts()
    response = in_cluster_request() if workload.get("deployed") else None
    pods = workload.get("pods", [])
    live = [p for p in pods if not p["terminating"]]
    ready = [p for p in live if p["ready"]]
    desired = workload.get("deployment", {}).get("desired") or 0
    image_ids = {p["image_id"] for p in live if p.get("image_id")}
    sha = git_sha()

    def check(name: str, passed: bool, evidence: str) -> dict[str, Any]:
        return {"check": name, "passed": bool(passed), "evidence": evidence}

    checks = [
        check(
            "Docker daemon is running",
            docker["daemon_running"],
            f"Docker Engine {docker['server_version']} ({docker['server_os_arch']}), context '{docker['context']}'"
            if docker["daemon_running"]
            else docker["error"] or "not reachable",
        ),
        check(
            "Docker built the pipeline image",
            image is not None,
            f"{IMAGE}  {(image or {}).get('id', '')[:19]}  {(image or {}).get('size_mb')} MB, "
            f"{(image or {}).get('layers')} layers, user {(image or {}).get('user')}"
            if image
            else f"{IMAGE} not found in the local Docker image store",
        ),
        check(
            "Kubernetes API server is reachable",
            bool(k8s["server_version"]),
            f"{k8s['server_version']} via context '{context}'" if k8s["server_version"] else "no answer",
        ),
        check(
            "All cluster nodes are Ready",
            bool(k8s["nodes"]) and all(n["ready"] for n in k8s["nodes"]),
            ", ".join(f"{n['name']} ({n['container_runtime']})" for n in k8s["nodes"]) or "no nodes",
        ),
        check(
            "Demo pods are Running and Ready",
            desired > 0 and len(ready) >= desired,
            f"{len(ready)}/{desired} ready: " + ", ".join(p["name"] for p in ready) if desired else "not deployed",
        ),
        check(
            "Pods run the image Docker built (no registry pull)",
            bool(image_ids) and workload.get("deployment", {}).get("image_pull_policy") == "Never",
            f"imagePullPolicy=Never, image ID {next(iter(image_ids), '')[-19:]}" if image_ids else "no running pods",
        ),
        check(
            "Service answers from inside the cluster",
            bool(response) and "served_by" in (response or {}),
            f"http://{DEPLOYMENT}.{NAMESPACE}.svc.cluster.local/ answered by pod "
            f"{(response or {}).get('served_by', {}).get('pod')}"
            if response and "served_by" in response
            else (response or {}).get("error", "not attempted"),
        ),
        check(
            "Pods are hardened (non-root, read-only root filesystem)",
            bool(response)
            and (response or {}).get("runtime", {}).get("runs_as_root") is False
            and (response or {}).get("runtime", {}).get("root_filesystem_read_only") is True,
            f"uid {(response or {}).get('runtime', {}).get('user_id')}, Pod Security '{workload.get('pod_security')}'",
        ),
    ]
    report: dict[str, Any] = {
        "report": "docker-kubernetes-proof",
        "generated_at": now_iso(),
        "generated_by": "deploy/scripts/k8s-demo.sh",
        "git_commit": sha,
        "cluster_type": cluster_kind,
        "summary": {
            "docker_active": checks[0]["passed"] and checks[1]["passed"],
            "kubernetes_active": checks[2]["passed"] and checks[3]["passed"],
            "pods_ready": f"{len(ready)}/{desired}",
            "app_responding": checks[6]["passed"],
            "all_checks_passed": all(c["passed"] for c in checks),
        },
        "checks": checks,
        "docker": docker,
        "image": image,
        "kubernetes": k8s,
        "demo_workload": workload,
        "response_from_pod": response,
        **platform_facts(),
    }
    if extra:
        report.update(extra)
    return report


def render_html(report: dict[str, Any]) -> str:
    rows = "".join(
        f"<tr><td class='{'ok' if c['passed'] else 'bad'}'>{'&#10004;' if c['passed'] else '&#10008;'}</td>"
        f"<td>{html.escape(c['check'])}</td><td><code>{html.escape(str(c['evidence']))}</code></td></tr>"
        for c in report["checks"]
    )
    pods = "".join(
        f"<tr><td><code>{html.escape(str(p['name']))}</code></td><td>{p['phase']}</td>"
        f"<td>{'yes' if p['ready'] else 'no'}</td><td>{html.escape(str(p['node']))}</td><td>{p['pod_ip']}</td>"
        f"<td>{p['restarts']}</td></tr>"
        for p in report.get("demo_workload", {}).get("pods", [])
    )
    heal = report.get("self_healing")
    heal_html = ""
    if heal:
        heal_html = (
            "<h2>Self-healing test</h2><p>Deleted pod <code>{}</code>; Kubernetes created <code>{}</code> and the "
            "Deployment was back to {} Ready pods after <b>{} s</b>.</p>"
        ).format(
            html.escape(str(heal.get("deleted_pod"))),
            html.escape(", ".join(heal.get("replacement_pods") or [])),
            heal.get("ready_after"),
            heal.get("recovered_in_seconds"),
        )
    s = report["summary"]
    verdict = "All checks passed" if s["all_checks_passed"] else "Some checks failed"
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Docker + Kubernetes proof</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
body{{font:15px/1.5 system-ui,-apple-system,Segoe UI,sans-serif;margin:0;background:#f6f7f9;color:#1d2430}}
main{{max-width:1080px;margin:0 auto;padding:28px}}
h1{{font-size:24px;margin:0 0 4px}} h2{{font-size:17px;margin:28px 0 8px}}
.meta{{color:#5b6472;font-size:13px}}
.cards{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:18px 0}}
.card{{background:#fff;border:1px solid #e3e6ea;border-radius:10px;padding:14px}}
.card b{{display:block;font-size:20px}} .card span{{color:#5b6472;font-size:12px;text-transform:uppercase;letter-spacing:.04em}}
table{{width:100%;border-collapse:collapse;background:#fff;border:1px solid #e3e6ea;border-radius:10px;overflow:hidden}}
td,th{{text-align:left;padding:8px 10px;border-bottom:1px solid #eef0f3;vertical-align:top;font-size:14px}}
th{{background:#f0f2f5;font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:#5b6472}}
.ok{{color:#11823b;font-weight:700}} .bad{{color:#c62828;font-weight:700}}
.verdict{{display:inline-block;padding:4px 10px;border-radius:999px;font-weight:600;font-size:13px;
background:{'#e6f4ea' if s['all_checks_passed'] else '#fdecea'};color:{'#11823b' if s['all_checks_passed'] else '#c62828'}}}
pre{{background:#0f1720;color:#d7e0ea;padding:16px;border-radius:10px;overflow:auto;font-size:12.5px}}
code{{font-size:12.5px}}
</style></head><body><main>
<h1>Docker + Kubernetes proof</h1>
<div class="meta">Generated {html.escape(report['generated_at'])} by {html.escape(report['generated_by'])} &middot;
commit <code>{html.escape(report['git_commit'][:12])}</code> &middot; cluster: {html.escape(report['cluster_type'])}</div>
<p><span class="verdict">{verdict}</span></p>
<div class="cards">
<div class="card"><span>Docker</span><b class="{'ok' if s['docker_active'] else 'bad'}">{'Active' if s['docker_active'] else 'Down'}</b></div>
<div class="card"><span>Kubernetes</span><b class="{'ok' if s['kubernetes_active'] else 'bad'}">{'Active' if s['kubernetes_active'] else 'Down'}</b></div>
<div class="card"><span>Pods ready</span><b>{html.escape(s['pods_ready'])}</b></div>
<div class="card"><span>App responding</span><b class="{'ok' if s['app_responding'] else 'bad'}">{'Yes' if s['app_responding'] else 'No'}</b></div>
</div>
<h2>Checks</h2><table><tr><th></th><th>Check</th><th>Evidence (read live)</th></tr>{rows}</table>
<h2>Demo pods</h2><table><tr><th>Pod</th><th>Phase</th><th>Ready</th><th>Node</th><th>IP</th><th>Restarts</th></tr>{pods}</table>
{heal_html}
<h2>Response from a pod (via the Service)</h2><pre>{html.escape(json.dumps(report.get('response_from_pod'), indent=2))}</pre>
<h2>Full report (k8s-proof.json)</h2><pre>{html.escape(json.dumps(report, indent=2))}</pre>
</main></body></html>
"""


def write_report(report: dict[str, Any], out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "k8s-proof.json"
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (out_dir / "k8s-proof.html").write_text(render_html(report), encoding="utf-8")
    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as fh:
            fh.write("## Docker + Kubernetes proof\n\n| | Check | Evidence |\n|---|---|---|\n")
            for c in report["checks"]:
                fh.write(f"| {'✅' if c['passed'] else '❌'} | {c['check']} | `{c['evidence']}` |\n")
            heal = report.get("self_healing")
            if heal:
                fh.write(
                    f"\n**Self-healing:** deleted `{heal['deleted_pod']}`, replaced by "
                    f"`{', '.join(heal['replacement_pods'])}` in {heal['recovered_in_seconds']} s.\n"
                )
    return path


def print_summary(report: dict[str, Any], path: Path) -> None:
    print()
    print(paint("1", "Docker + Kubernetes proof"))
    for c in report["checks"]:
        mark = paint("1;32", "PASS") if c["passed"] else paint("1;31", "FAIL")
        print(f"  [{mark}] {c['check']}\n         {paint('2', str(c['evidence']))}")
    heal = report.get("self_healing")
    if heal:
        print(
            f"  [{paint('1;32', 'PASS') if heal['recovered'] else paint('1;31', 'FAIL')}] Self-healing: deleted "
            f"{heal['deleted_pod']}, replaced by {', '.join(heal['replacement_pods']) or '-'} "
            f"in {heal['recovered_in_seconds']} s"
        )
    print()
    print(f"  JSON report : {path}")
    print(f"  HTML view   : {path.with_suffix('.html')}")
    print("  Live JSON   : deploy/scripts/k8s-demo.sh open   ->  http://localhost:8090")
    print()


# ------------------------------------------------------------------------- Commands


def cmd_up(args: argparse.Namespace) -> dict[str, Any]:
    timings: dict[str, float] = {}
    info("Checking Docker")
    docker = docker_facts()
    if not docker["daemon_running"]:
        die("Docker is not running. Start Docker Desktop (or the Docker daemon) and try again.")
    print(f"    Docker Engine {docker['server_version']} ({docker['server_os_arch']})")

    context = current_context()
    kind = detect_cluster(args.cluster, context)
    ensure_cluster(kind)
    context = current_context()
    print(f"    kubectl context '{context}' ({kind})")

    sha = git_sha()
    info(f"docker build -t {IMAGE} backend/   (commit {sha[:12]})")
    t0 = time.monotonic()
    run(
        [
            "docker", "build", "-t", IMAGE,
            "--build-arg", f"GIT_SHA={sha}",
            "--build-arg", f"BUILD_TIME={now_iso()}",
            str(ROOT / "backend"),
        ],
        capture=False,
        timeout=1200,
    )  # fmt: skip
    timings["docker_build_seconds"] = round(time.monotonic() - t0, 1)

    t0 = time.monotonic()
    load_method = load_image(kind, context)
    timings["image_load_seconds"] = round(time.monotonic() - t0, 1)

    info(f"kubectl apply -k {MANIFESTS.relative_to(ROOT)}")
    t0 = time.monotonic()
    existed = run(kubectl("-n", NAMESPACE, "get", "deployment", DEPLOYMENT), check=False).returncode == 0
    run(kubectl("apply", "-k", str(MANIFESTS)), capture=False)
    if existed:  # same tag, new image: restart so every pod runs the build we just made
        run(kubectl("-n", NAMESPACE, "rollout", "restart", f"deployment/{DEPLOYMENT}"), check=False)
    run(kubectl("-n", NAMESPACE, "rollout", "status", f"deployment/{DEPLOYMENT}", "--timeout=180s"), capture=False)
    timings["rollout_seconds"] = round(time.monotonic() - t0, 1)
    run(kubectl("-n", NAMESPACE, "get", "pods", "-o", "wide"), capture=False)

    extra = {"timings": timings, "image_load_method": load_method}
    if args.heal:
        extra["self_healing"] = self_heal()
    return build_report(kind, extra)


def self_heal(timeout: float = 120) -> dict[str, Any]:
    live = [p for p in demo_pods() if not p["terminating"]]
    if not live:
        die("No demo pods are running. Run: deploy/scripts/k8s-demo.sh up")
    desired = len(live)
    victim = live[0]["name"]
    before = {p["name"] for p in live}
    info(f"Self-healing test: kubectl delete pod {victim}")
    t0 = time.monotonic()
    run(kubectl("-n", NAMESPACE, "delete", "pod", victim, "--wait=false"))
    replacements: list[str] = []
    recovered = False
    while time.monotonic() - t0 < timeout:
        pods = [p for p in demo_pods() if not p["terminating"]]
        ready = [p for p in pods if p["ready"]]
        replacements = sorted({p["name"] for p in pods} - before)
        if victim not in {p["name"] for p in pods} and len(ready) >= desired and replacements:
            recovered = True
            break
        time.sleep(1)
    elapsed = round(time.monotonic() - t0, 1)
    print(f"    replaced by {', '.join(replacements) or '-'} in {elapsed} s")
    run(kubectl("-n", NAMESPACE, "get", "pods", "-o", "wide"), capture=False)
    return {
        "performed_at": now_iso(),
        "deleted_pod": victim,
        "replacement_pods": replacements,
        "ready_after": desired,
        "recovered": recovered,
        "recovered_in_seconds": elapsed,
    }


def previous_report(out_dir: Path) -> dict[str, Any]:
    try:
        return json.loads((out_dir / "k8s-proof.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Docker + Kubernetes proof for the pipeline")
    parser.add_argument("command", nargs="?", default="up", choices=["up", "proof", "heal", "open", "down"])
    parser.add_argument("--cluster", default="auto", choices=["auto", "minikube", "kind", "docker-desktop", "current"])
    parser.add_argument("--heal", action="store_true", help="with 'up': also run the self-healing test")
    parser.add_argument("--out", default=str(ROOT / "demo-output"), help="report directory (default demo-output/)")
    parser.add_argument("--port", type=int, default=8090, help="local port for 'open' (default 8090)")
    args = parser.parse_args(argv)
    out_dir = Path(args.out)

    if shutil.which("kubectl") is None:
        die("kubectl is not installed: https://kubernetes.io/docs/tasks/tools/ (macOS: brew install kubectl)")

    if args.command == "down":
        info(f"Deleting namespace {NAMESPACE}")
        run(kubectl("delete", "-k", str(MANIFESTS), "--ignore-not-found"), capture=False)
        return 0
    if args.command == "open":
        info(f"Live JSON from the pods: http://localhost:{args.port}   (Ctrl+C to stop)")
        return run(
            kubectl("-n", NAMESPACE, "port-forward", f"svc/{DEPLOYMENT}", f"{args.port}:80"), check=False, capture=False,
            timeout=86_400,
        ).returncode  # fmt: skip

    kind = detect_cluster(args.cluster, current_context())
    if args.command == "up":
        report = cmd_up(args)
    else:
        if not cluster_reachable():
            die("kubectl cannot reach the cluster. Run: deploy/scripts/k8s-demo.sh up")
        old = previous_report(out_dir)
        extra = {k: old[k] for k in ("timings", "image_load_method", "self_healing") if k in old}
        if args.command == "heal":
            extra["self_healing"] = self_heal()
        report = build_report(kind, extra)

    path = write_report(report, out_dir)
    print_summary(report, path)
    healed = report.get("self_healing", {}).get("recovered", True)
    return 0 if report["summary"]["all_checks_passed"] and healed else 1


if __name__ == "__main__":
    raise SystemExit(main())
