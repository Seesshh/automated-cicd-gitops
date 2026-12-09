from sqlalchemy import select

from app.config import get_settings
from app.models import ClusterSnapshot, Deployment, ErrorEvent, UIEvent
from app.services import cluster

HEALTHY_K8S = {
    "namespace_exists": True,
    "workloads": [
        {
            "kind": "Deployment",
            "name": "backend-api",
            "desired": 2,
            "ready": 2,
            "updated": 2,
            "available": 2,
            "images": ["ghcr.io/x/backend@sha256:1"],
            "progress_reason": "NewReplicaSetAvailable",
            "generation_observed": True,
        },
    ],
    "pods": [],
    "hpas": [],
    "events": [
        {
            "reason": "BackOff",
            "message": "Back-off restarting failed container",
            "object": "Pod/api-1",
            "count": 3,
            "last_seen": "2026-11-06T10:00:00Z",
        }
    ],
}


def application(phase="Succeeded", health="Healthy", revision="feedc0ffee1234567890"):
    return {
        "metadata": {"name": "pipeline-dashboard"},
        "spec": {
            "source": {
                "repoURL": "https://github.com/x/y",
                "path": "deploy/k8s/overlays/minikube",
                "targetRevision": "main",
            },
            "syncPolicy": {"automated": {"selfHeal": True}},
        },
        "status": {
            "sync": {"status": "Synced", "revision": revision},
            "health": {"status": health},
            "operationState": {"phase": phase, "message": "sync done", "syncResult": {"revision": revision}},
            "history": [{"id": 1, "revision": revision, "deployedAt": "2026-11-06T10:05:00Z"}],
            "resources": [
                {"kind": "Deployment", "name": "backend-api", "status": "Synced", "health": {"status": health}}
            ],
        },
    }


class FakeReader:
    def __init__(self, app):
        self.app = app

    def kubernetes_state(self, namespace):
        return HEALTHY_K8S

    def argocd_application(self, namespace, name):
        return self.app


def test_disabled_cluster_is_reported_unavailable(db):
    result = cluster.collect(db, get_settings())
    db.commit()
    assert result["available"] is False
    snap = db.scalar(select(ClusterSnapshot).where(ClusterSnapshot.kind == "kubernetes"))
    assert snap.available is False and "disabled" in snap.error


def test_matching_revision_moves_deployment_to_healthy(db):
    old = Deployment(environment="minikube", target="kubernetes", status="healthy", gitops_revision="0ld")
    new = Deployment(
        environment="minikube", target="kubernetes", status="pending", gitops_revision="feedc0ffee1234567890"
    )
    db.add_all([old, new])
    db.commit()
    cluster.collect(db, get_settings(), reader=FakeReader(application()))
    db.commit()
    db.refresh(new)
    db.refresh(old)
    assert new.status == "healthy" and new.finished_at is not None
    assert old.status == "superseded"
    assert new.events[-1].source == "argocd"
    argo = db.scalar(select(ClusterSnapshot).where(ClusterSnapshot.kind == "argocd"))
    assert argo.data["sync_status"] == "Synced" and argo.data["auto_sync"] is True
    # Warning events become error records
    assert db.scalar(select(ErrorEvent).where(ErrorEvent.source == "kubernetes")).title.startswith("BackOff")


def test_degraded_application_marks_deployment_and_records_error(db):
    dep = Deployment(
        environment="minikube", target="kubernetes", status="syncing", gitops_revision="feedc0ffee1234567890"
    )
    db.add(dep)
    db.commit()
    cluster.collect(db, get_settings(), reader=FakeReader(application(health="Degraded")))
    db.commit()
    db.refresh(dep)
    assert dep.status == "degraded"
    assert db.scalar(select(ErrorEvent).where(ErrorEvent.source == "argocd")) is not None


def test_other_revisions_and_simulated_deployments_are_untouched(db):
    other = Deployment(environment="minikube", target="kubernetes", status="pending", gitops_revision="aaaaaaa")
    sim = Deployment(environment="local-simulation", target="simulated", status="simulated")
    db.add_all([other, sim])
    db.commit()
    cluster.collect(db, get_settings(), reader=FakeReader(application()))
    db.commit()
    db.refresh(other)
    db.refresh(sim)
    assert other.status == "pending" and sim.status == "simulated"


def test_missing_application_is_explained(db):
    cluster.collect(db, get_settings(), reader=FakeReader(None))
    db.commit()
    argo = db.scalar(select(ClusterSnapshot).where(ClusterSnapshot.kind == "argocd"))
    assert argo.available is False and "not found" in argo.error


def test_cluster_endpoint_shows_snapshots(client, db):
    cluster.collect(db, get_settings(), reader=FakeReader(application()))
    db.commit()
    body = client.get("/api/v1/cluster").json()
    assert body["kubernetes"]["available"] is True
    assert body["argocd"]["data"]["health_status"] == "Healthy"


def test_argocd_webhook_requires_token(client):
    from app.main import app

    assert client.post("/api/v1/webhooks/argocd", json={}).status_code == 503
    settings = get_settings().model_copy(update={"argocd_webhook_token": "tok"})
    app.dependency_overrides[get_settings] = lambda: settings
    assert client.post("/api/v1/webhooks/argocd", json={}, headers={"Authorization": "Bearer nope"}).status_code == 401
    ok = client.post("/api/v1/webhooks/argocd", json={"phase": "Succeeded"}, headers={"Authorization": "Bearer tok"})
    assert ok.status_code == 200 and "Succeeded" in ok.json()["detail"]


def test_sse_stream_replays_after_last_event_id(client, db):
    db.add(UIEvent(type="run.updated", entity_id=1))
    db.commit()
    first_id = db.scalar(select(UIEvent.id))
    db.add(UIEvent(type="deployment.updated", entity_id=4))
    db.commit()
    with client.stream("GET", "/api/v1/events/stream", headers={"Last-Event-ID": str(first_id)}) as resp:
        assert resp.headers["content-type"].startswith("text/event-stream")
        text = "".join(resp.iter_text())
    assert "event: ready" in text
    assert "event: deployment.updated" in text
    assert "event: run.updated" not in text  # already seen by this client
    assert ": keep-alive" in text
