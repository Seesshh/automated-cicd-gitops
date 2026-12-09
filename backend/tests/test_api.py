from datetime import timedelta

from app.config import get_settings
from app.db import utcnow
from app.models import Deployment, ErrorEvent, PipelineRun, PipelineStage, TestReport


def test_health_and_version(client):
    assert client.get("/healthz/live").json() == {"status": "ok"}
    assert client.get("/healthz/ready").json() == {"status": "ready"}
    body = client.get("/api/v1/version").json()
    assert body["environment"] == "test" and "git_sha" in body


def test_openapi_docs_available(client):
    assert client.get("/docs").status_code == 200
    paths = client.get("/openapi.json").json()["paths"]
    for path in ("/api/v1/runs", "/api/v1/pipelines/local", "/api/v1/webhooks/github", "/api/v1/cluster"):
        assert path in paths


def test_empty_database_gives_empty_lists_and_null_metrics(client):
    runs = client.get("/api/v1/runs").json()
    assert runs == {"items": [], "page": 1, "per_page": 25, "total": 0}
    overview = client.get("/api/v1/overview").json()
    assert overview["runs"]["total"] == 0
    assert overview["runs"]["success_rate"] is None
    assert overview["delivery"]["change_failure_rate"] is None
    assert overview["latest_tests"] == []


def test_not_found_uses_problem_json(client):
    resp = client.get("/api/v1/runs/12345")
    assert resp.status_code == 404
    assert resp.headers["content-type"].startswith("application/problem+json")
    assert resp.json()["title"] == "Not Found"


def test_validation_error_is_problem_json(client):
    resp = client.get("/api/v1/runs", params={"per_page": 1000})
    assert resp.status_code == 422
    assert resp.json()["errors"][0]["loc"][-1] == "per_page"


def _seed(db):
    now = utcnow()
    ok = PipelineRun(
        source="github",
        external_id="1",
        workflow_name="ci",
        event="push",
        branch="main",
        status="completed",
        conclusion="success",
        created_at=now - timedelta(hours=2),
        started_at=now - timedelta(hours=2),
        completed_at=now - timedelta(hours=2) + timedelta(minutes=4),
    )
    bad = PipelineRun(
        source="local",
        workflow_name="local",
        event="manual",
        status="completed",
        conclusion="failure",
        created_at=now - timedelta(hours=1),
        started_at=now - timedelta(hours=1),
        completed_at=now - timedelta(minutes=58),
    )
    bad.stages = [PipelineStage(position=0, key="backend-test", name="Backend tests", status="failure")]
    db.add_all([ok, bad])
    db.flush()
    db.add(TestReport(run_id=ok.id, component="backend", framework="pytest", total=10, passed=9, failed=1))
    db.add(
        Deployment(
            run_id=ok.id,
            environment="minikube",
            target="kubernetes",
            status="healthy",
            gitops_revision="abc",
            finished_at=now - timedelta(minutes=100),
        )
    )
    db.add(Deployment(run_id=bad.id, environment="local-simulation", target="simulated", status="simulated"))
    db.add(ErrorEvent(source="local", title="boom", message="x", fingerprint="f1"))
    db.commit()
    return ok, bad


def test_runs_filters_detail_and_overview(client, db):
    ok, bad = _seed(db)
    listed = client.get("/api/v1/runs").json()
    assert [r["id"] for r in listed["items"]] == [bad.id, ok.id]
    assert client.get("/api/v1/runs", params={"source": "github"}).json()["total"] == 1
    detail = client.get(f"/api/v1/runs/{bad.id}").json()
    assert detail["stages"][0]["status"] == "failure"
    assert client.get(f"/api/v1/runs/{ok.id}/tests").json()[0]["passed"] == 9

    overview = client.get("/api/v1/overview").json()
    assert overview["runs"]["total"] == 2
    assert overview["runs"]["success_rate"] == 50.0
    assert overview["delivery"]["deployments"] == 1  # simulated deployments never count
    assert overview["open_errors"] == 1
    assert overview["latest_simulated_deployment_id"] is not None

    deployments = client.get("/api/v1/deployments", params={"target": "simulated"}).json()
    assert deployments["total"] == 1 and deployments["items"][0]["status"] == "simulated"


def test_error_resolution(client, db):
    _seed(db)
    err_id = client.get("/api/v1/errors").json()["items"][0]["id"]
    resp = client.patch(f"/api/v1/errors/{err_id}", json={"status": "resolved"})
    assert resp.status_code == 200 and resp.json()["status"] == "resolved"
    assert client.patch(f"/api/v1/errors/{err_id}", json={"status": "bogus"}).status_code == 422


def test_admin_token_protects_mutations(client):
    from app.main import app

    settings = get_settings().model_copy(update={"admin_token": "s3cret"})
    app.dependency_overrides[get_settings] = lambda: settings
    assert client.post("/api/v1/pipelines/local", json={}).status_code == 401
    assert client.post("/api/v1/cluster/refresh").status_code == 401
    # reads stay open
    assert client.get("/api/v1/runs").status_code == 200


def test_system_status_reports_configuration(client):
    body = client.get("/api/v1/system/status").json()
    assert body["database"] == "sqlite"
    assert body["github"]["repository"] is None
    assert body["kubernetes"]["mode"] == "false"
    assert body["local_pipeline"]["enabled"] is True


def test_cluster_refresh_when_disabled_reports_unavailable(client):
    body = client.post("/api/v1/cluster/refresh").json()
    assert body["kubernetes"]["available"] is False
    assert "KUBERNETES_ENABLED=false" in body["kubernetes"]["error"]


def test_github_sync_requires_configuration(client):
    resp = client.post("/api/v1/github/sync")
    assert resp.status_code == 503
