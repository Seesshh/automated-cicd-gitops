"""Read-only view of the Kubernetes namespace and the Argo CD Application.

Nothing here changes the cluster. When no cluster is configured the snapshot
says so, and no deployment is ever reported healthy without Argo CD and
Kubernetes confirming it.
"""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import utcnow
from app.events import emit, record_error
from app.models import ClusterSnapshot, Deployment, DeploymentEvent

log = logging.getLogger(__name__)


class ClusterUnavailableError(RuntimeError):
    pass


class ClusterReader(Protocol):
    """What the collector needs from Kubernetes; tests pass a fake."""

    def kubernetes_state(self, namespace: str) -> dict[str, Any]: ...

    def argocd_application(self, namespace: str, name: str) -> dict[str, Any] | None: ...


class KubernetesClusterReader:
    """Implementation backed by the official client (in-cluster or kubeconfig)."""

    TIMEOUT = 5

    def __init__(self) -> None:
        try:
            from kubernetes import client, config
            from kubernetes.config.config_exception import ConfigException
        except ImportError as exc:  # pragma: no cover - dependency is in requirements
            raise ClusterUnavailableError("kubernetes Python client is not installed") from exc
        try:
            config.load_incluster_config()
            self.mode = "in-cluster"
        except ConfigException:
            try:
                config.load_kube_config()
                self.mode = "kubeconfig"
            except (ConfigException, FileNotFoundError, TypeError) as exc:
                raise ClusterUnavailableError(
                    "No Kubernetes configuration found (no in-cluster service account and no "
                    "usable ~/.kube/config). Start Minikube or set KUBERNETES_ENABLED=false."
                ) from exc
        self._client = client
        self._api_client = client.ApiClient()
        self.core = client.CoreV1Api(self._api_client)
        self.apps = client.AppsV1Api(self._api_client)
        self.autoscaling = client.AutoscalingV2Api(self._api_client)
        self.custom = client.CustomObjectsApi(self._api_client)

    def _call(self, fn, *args, **kwargs):
        from kubernetes.client.exceptions import ApiException

        try:
            return fn(*args, _request_timeout=self.TIMEOUT, **kwargs)
        except ApiException as exc:
            if exc.status == 404:
                return None
            raise ClusterUnavailableError(f"Kubernetes API error {exc.status}: {exc.reason}") from exc
        except Exception as exc:  # urllib3 connection errors, timeouts
            raise ClusterUnavailableError(f"Kubernetes API unreachable: {exc}") from exc

    def kubernetes_state(self, namespace: str) -> dict[str, Any]:
        sanitize = self._api_client.sanitize_for_serialization
        ns = self._call(self.core.read_namespace, namespace)
        if ns is None:
            return {"namespace_exists": False, "workloads": [], "pods": [], "hpas": [], "events": []}
        deployments = self._call(self.apps.list_namespaced_deployment, namespace)
        statefulsets = self._call(self.apps.list_namespaced_stateful_set, namespace)
        pods = self._call(self.core.list_namespaced_pod, namespace)
        hpas = self._call(self.autoscaling.list_namespaced_horizontal_pod_autoscaler, namespace)
        events = self._call(self.core.list_namespaced_event, namespace, field_selector="type=Warning")
        return {
            "namespace_exists": True,
            "workloads": [
                summarise_workload(sanitize(d), "Deployment") for d in (deployments.items if deployments else [])
            ]
            + [summarise_workload(sanitize(s), "StatefulSet") for s in (statefulsets.items if statefulsets else [])],
            "pods": [summarise_pod(sanitize(p)) for p in (pods.items if pods else [])],
            "hpas": [summarise_hpa(sanitize(h)) for h in (hpas.items if hpas else [])],
            "events": [summarise_event(sanitize(e)) for e in (events.items if events else [])][-20:],
        }

    def argocd_application(self, namespace: str, name: str) -> dict[str, Any] | None:
        return self._call(
            self.custom.get_namespaced_custom_object,
            "argoproj.io",
            "v1alpha1",
            namespace,
            "applications",
            name,
        )


# --------------------------------------------------------------------------
# Summaries: keep only what the dashboard shows (plain JSON, stable order)
# --------------------------------------------------------------------------


def summarise_workload(obj: dict[str, Any], kind: str) -> dict[str, Any]:
    meta, spec, status = obj.get("metadata", {}), obj.get("spec", {}), obj.get("status", {})
    containers = spec.get("template", {}).get("spec", {}).get("containers", [])
    conditions = status.get("conditions") or []
    progressing = next((c for c in conditions if c.get("type") == "Progressing"), {})
    return {
        "kind": kind,
        "name": meta.get("name"),
        "desired": spec.get("replicas", 1),
        "ready": status.get("readyReplicas", 0) or 0,
        "updated": status.get("updatedReplicas", 0) or 0,
        "available": status.get("availableReplicas", 0) or 0,
        "images": [c.get("image") for c in containers],
        "progress_reason": progressing.get("reason"),
        "generation_observed": status.get("observedGeneration") == meta.get("generation"),
    }


def summarise_pod(obj: dict[str, Any]) -> dict[str, Any]:
    meta, status = obj.get("metadata", {}), obj.get("status", {})
    statuses = status.get("containerStatuses") or []
    waiting = [
        (cs.get("state") or {}).get("waiting", {}).get("reason")
        for cs in statuses
        if (cs.get("state") or {}).get("waiting")
    ]
    return {
        "name": meta.get("name"),
        "phase": status.get("phase"),
        "ready": bool(statuses) and all(cs.get("ready") for cs in statuses),
        "restarts": sum(int(cs.get("restartCount", 0)) for cs in statuses),
        "image_ids": [cs.get("imageID") for cs in statuses],
        "waiting_reason": waiting[0] if waiting else None,
        "node": (obj.get("spec") or {}).get("nodeName"),
        "started_at": status.get("startTime"),
    }


def summarise_hpa(obj: dict[str, Any]) -> dict[str, Any]:
    spec, status = obj.get("spec", {}), obj.get("status", {})
    cpu = None
    for metric in status.get("currentMetrics") or []:
        resource = metric.get("resource") or {}
        if resource.get("name") == "cpu":
            cpu = (resource.get("current") or {}).get("averageUtilization")
    return {
        "name": obj.get("metadata", {}).get("name"),
        "target": (spec.get("scaleTargetRef") or {}).get("name"),
        "min": spec.get("minReplicas"),
        "max": spec.get("maxReplicas"),
        "current": status.get("currentReplicas"),
        "desired": status.get("desiredReplicas"),
        "cpu_utilisation": cpu,
    }


def summarise_event(obj: dict[str, Any]) -> dict[str, Any]:
    involved = obj.get("involvedObject") or {}
    return {
        "reason": obj.get("reason"),
        "message": (obj.get("message") or "")[:500],
        "object": f"{involved.get('kind')}/{involved.get('name')}",
        "count": obj.get("count") or 1,
        "last_seen": obj.get("lastTimestamp") or obj.get("eventTime"),
    }


def summarise_application(app: dict[str, Any]) -> dict[str, Any]:
    status = app.get("status") or {}
    sync = status.get("sync") or {}
    health = status.get("health") or {}
    op = status.get("operationState") or {}
    source = (app.get("spec") or {}).get("source") or {}
    return {
        "name": (app.get("metadata") or {}).get("name"),
        "repo_url": source.get("repoURL"),
        "path": source.get("path"),
        "target_revision": source.get("targetRevision"),
        "sync_status": sync.get("status", "Unknown"),
        "revision": sync.get("revision"),
        "health_status": health.get("status", "Unknown"),
        "operation_phase": op.get("phase"),
        "operation_message": (op.get("message") or "")[:1000] or None,
        "operation_revision": ((op.get("syncResult") or {}).get("revision")),
        "reconciled_at": status.get("reconciledAt"),
        "auto_sync": bool(((app.get("spec") or {}).get("syncPolicy") or {}).get("automated")),
        "conditions": [
            {"type": c.get("type"), "message": (c.get("message") or "")[:500]} for c in status.get("conditions") or []
        ],
        "resources": [
            {
                "kind": r.get("kind"),
                "name": r.get("name"),
                "status": r.get("status"),
                "health": (r.get("health") or {}).get("status"),
            }
            for r in status.get("resources") or []
        ],
        "history": [
            {
                "id": h.get("id"),
                "revision": h.get("revision"),
                "deployed_at": h.get("deployedAt"),
            }
            for h in (status.get("history") or [])[-10:]
        ][::-1],
    }


# --------------------------------------------------------------------------
# Collector
# --------------------------------------------------------------------------


def _store(db: Session, kind: str, *, available: bool, data: dict[str, Any], error: str | None) -> bool:
    snap = db.scalar(select(ClusterSnapshot).where(ClusterSnapshot.kind == kind))
    payload = json.dumps({"a": available, "d": data, "e": error}, sort_keys=True, default=str)
    digest = hashlib.sha256(payload.encode()).hexdigest()
    if snap is None:
        snap = ClusterSnapshot(kind=kind)
        db.add(snap)
    changed = snap.content_hash != digest
    snap.available, snap.data, snap.error, snap.content_hash = available, data, error, digest
    snap.observed_at = utcnow()
    db.flush()
    return changed


def build_reader(settings: Settings) -> ClusterReader:
    if settings.kubernetes_enabled == "false":
        raise ClusterUnavailableError("Kubernetes integration disabled (KUBERNETES_ENABLED=false).")
    return KubernetesClusterReader()


def collect(db: Session, settings: Settings, reader: ClusterReader | None = None) -> dict[str, Any]:
    """Refresh both snapshots and move deployments forward. Never raises for an
    unavailable cluster: that is a state, not an error."""
    try:
        reader = reader or build_reader(settings)
    except ClusterUnavailableError as exc:
        changed = _store(db, "kubernetes", available=False, data={}, error=str(exc))
        changed |= _store(db, "argocd", available=False, data={}, error=str(exc))
        if changed:
            emit(db, "cluster.updated")
        return {"available": False, "error": str(exc)}

    changed = False
    try:
        k8s = reader.kubernetes_state(settings.k8s_namespace)
        changed |= _store(db, "kubernetes", available=True, data=k8s, error=None)
        _record_warning_events(db, k8s)
    except ClusterUnavailableError as exc:
        changed |= _store(db, "kubernetes", available=False, data={}, error=str(exc))
        k8s = None

    app_summary = None
    try:
        app = reader.argocd_application(settings.argocd_namespace, settings.argocd_app_name)
        if app is None:
            changed |= _store(
                db,
                "argocd",
                available=False,
                data={},
                error=(
                    f"Argo CD Application '{settings.argocd_app_name}' not found in namespace "
                    f"'{settings.argocd_namespace}'. See deploy/README.md to install it."
                ),
            )
        else:
            app_summary = summarise_application(app)
            changed |= _store(db, "argocd", available=True, data=app_summary, error=None)
    except ClusterUnavailableError as exc:
        changed |= _store(db, "argocd", available=False, data={}, error=str(exc))

    if app_summary is not None:
        advance_deployments(db, app_summary, k8s)
    if changed:
        emit(db, "cluster.updated")
    return {"available": k8s is not None, "argocd": app_summary is not None}


def _record_warning_events(db: Session, k8s: dict[str, Any]) -> None:
    for ev in k8s.get("events", []):
        if ev.get("reason") in {"BackOff", "Failed", "FailedScheduling", "Unhealthy", "FailedMount", "ErrImagePull"}:
            record_error(
                db,
                source="kubernetes",
                severity="warning",
                title=f"{ev['reason']}: {ev['object']}",
                message=ev.get("message") or "",
                key=f"{ev['reason']}:{ev['object']}",
                context={"count": ev.get("count"), "last_seen": ev.get("last_seen")},
            )


def _rollout_complete(k8s: dict[str, Any] | None) -> bool:
    if not k8s or not k8s.get("namespace_exists"):
        return False
    workloads = [w for w in k8s.get("workloads", []) if w["kind"] == "Deployment"]
    return bool(workloads) and all(
        w["generation_observed"] and w["updated"] >= w["desired"] and w["available"] >= w["desired"] for w in workloads
    )


def advance_deployments(db: Session, app: dict[str, Any], k8s: dict[str, Any] | None) -> None:
    """Move Kubernetes deployments through their states using what Argo CD and
    Kubernetes report for the matching GitOps revision."""
    active = db.scalars(
        select(Deployment).where(
            Deployment.target == "kubernetes",
            Deployment.status.in_(["pending", "syncing", "progressing", "degraded"]),
        )
    ).all()
    for dep in active:
        rev = dep.gitops_revision or ""
        live_rev = app.get("revision") or ""
        op_rev = app.get("operation_revision") or ""
        if not rev or (not live_rev.startswith(rev[:7]) and not op_rev.startswith(rev[:7])):
            continue
        phase, health = app.get("operation_phase"), app.get("health_status")
        if phase == "Running":
            new = "syncing"
        elif phase in {"Failed", "Error"}:
            new = "failed"
        elif health == "Degraded":
            new = "degraded"
        elif health == "Healthy" and app.get("sync_status") == "Synced" and _rollout_complete(k8s):
            new = "healthy"
        else:
            new = "progressing"
        if new != dep.status:
            dep.status = new
            dep.message = {
                "syncing": "Argo CD is applying the manifests.",
                "progressing": "Synced; waiting for the rollout to finish.",
                "healthy": "Argo CD reports Synced and Healthy; every Deployment is available.",
                "degraded": "Argo CD reports Degraded. The previous pods keep serving.",
                "failed": app.get("operation_message") or "Argo CD sync failed.",
            }[new]
            dep.events.append(DeploymentEvent(source="argocd", type=f"status.{new}", message=dep.message))
            if new in {"healthy", "failed"}:
                dep.finished_at = utcnow()
            if new == "healthy":
                for older in db.scalars(
                    select(Deployment).where(
                        Deployment.target == "kubernetes",
                        Deployment.status == "healthy",
                        Deployment.id != dep.id,
                    )
                ):
                    older.status = "superseded"
            if new in {"failed", "degraded"}:
                record_error(
                    db,
                    source="argocd",
                    title=f"Deployment {rev[:7]} {new}",
                    message=dep.message or "",
                    key=f"deploy:{dep.id}:{new}",
                    context={"revision": rev},
                )
            emit(db, "deployment.updated", dep.id)
