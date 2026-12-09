"""Overview figures, all computed from stored records."""

from __future__ import annotations

from datetime import timedelta
from statistics import median
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import utcnow
from app.models import ClusterSnapshot, Deployment, ErrorEvent, PipelineRun, TestReport


def overview(db: Session, days: int = 30) -> dict[str, Any]:
    since = utcnow() - timedelta(days=days)
    runs = db.scalars(select(PipelineRun).where(PipelineRun.created_at >= since)).all()
    completed = [r for r in runs if r.status == "completed" and r.conclusion in {"success", "failure"}]
    durations = [r.duration_seconds for r in completed if r.duration_seconds is not None]

    latest_run = db.scalar(select(PipelineRun).order_by(PipelineRun.created_at.desc()).limit(1))
    latest_report_run = db.scalar(select(TestReport.run_id).order_by(TestReport.created_at.desc()).limit(1))
    latest_tests = (
        db.scalars(select(TestReport).where(TestReport.run_id == latest_report_run)).all() if latest_report_run else []
    )

    real = db.scalars(select(Deployment).where(Deployment.target == "kubernetes", Deployment.created_at >= since)).all()
    healthy = [d for d in real if d.status in {"healthy", "superseded"} and d.finished_at]
    failed = [d for d in real if d.status in {"failed", "degraded"}]
    lead_times = [
        (d.finished_at - d.run.created_at).total_seconds() / 60 for d in healthy if d.run is not None and d.finished_at
    ]

    snapshots = {s.kind: s for s in db.scalars(select(ClusterSnapshot)).all()}
    k8s, argo = snapshots.get("kubernetes"), snapshots.get("argocd")

    def latest_deployment(target: str) -> Deployment | None:
        return db.scalar(
            select(Deployment).where(Deployment.target == target).order_by(Deployment.created_at.desc()).limit(1)
        )

    return {
        "window_days": days,
        "runs": {
            "total": len(runs),
            "local": sum(r.source == "local" for r in runs),
            "github": sum(r.source == "github" for r in runs),
            "in_progress": sum(r.status != "completed" for r in runs),
            "success_rate": round(100 * sum(r.conclusion == "success" for r in completed) / len(completed), 1)
            if completed
            else None,
            "median_duration_seconds": round(median(durations), 1) if durations else None,
        },
        "latest_run_id": latest_run.id if latest_run else None,
        "latest_tests": [
            {
                "component": t.component,
                "total": t.total,
                "passed": t.passed,
                "failed": t.failed + t.errors,
                "coverage_pct": t.coverage_pct,
                "run_id": t.run_id,
            }
            for t in latest_tests
        ],
        "latest_deployment_id": (d.id if (d := latest_deployment("kubernetes")) else None),
        "latest_simulated_deployment_id": (d.id if (d := latest_deployment("simulated")) else None),
        "delivery": {
            "deployments": len(real),
            "deployments_per_week": round(len(healthy) / (days / 7), 2) if real else None,
            "median_lead_time_minutes": round(median(lead_times), 1) if lead_times else None,
            "change_failure_rate": round(100 * len(failed) / len(real), 1) if real else None,
        },
        "cluster": {
            "kubernetes_available": bool(k8s and k8s.available),
            "argocd_available": bool(argo and argo.available),
            "sync_status": (argo.data or {}).get("sync_status") if argo and argo.available else None,
            "health_status": (argo.data or {}).get("health_status") if argo and argo.available else None,
            "observed_at": k8s.observed_at if k8s else None,
        },
        "open_errors": db.scalar(select(func.count()).select_from(ErrorEvent).where(ErrorEvent.status == "open")) or 0,
    }


def test_trends(db: Session, limit: int = 30) -> list[dict[str, Any]]:
    rows = db.scalars(select(TestReport).order_by(TestReport.created_at.desc()).limit(limit * 2)).all()
    return [
        {
            "run_id": r.run_id,
            "component": r.component,
            "created_at": r.created_at,
            "total": r.total,
            "passed": r.passed,
            "failed": r.failed + r.errors,
            "skipped": r.skipped,
            "duration_ms": r.duration_ms,
            "coverage_pct": r.coverage_pct,
            "pass_rate": round(100 * r.passed / r.total, 1) if r.total else None,
        }
        for r in reversed(rows)
    ]
