import { Link } from 'react-router-dom'
import { useDeployment, useOverview, useRun } from '../api/queries'
import type { Overview } from '../api/types'
import { PageHeader } from '../components/Layout'
import { StageTimeline } from '../components/StageTimeline'
import { Card, EmptyState, QueryView, StatTile, StatusBadge } from '../components/ui'
import { formatDuration, percent, runState, shortSha, timeAgo } from '../lib/format'

function LatestRun({ id }: { id: number }) {
  const run = useRun(id)
  return (
    <QueryView query={run}>
      {(r) => (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <Link to={`/pipelines/${r.id}`} className="font-medium text-sky-700 hover:underline">
              {r.source === 'github' ? `GitHub run #${r.run_number}` : `Local run #${r.id}`}
            </Link>
            <StatusBadge status={runState(r)} />
            <span className="text-slate-500">
              {shortSha(r.commit_sha)} · {r.branch ?? 'working tree'} · {timeAgo(r.created_at)}
            </span>
          </div>
          <StageTimeline stages={r.stages} />
        </div>
      )}
    </QueryView>
  )
}

function DeploymentSummary({ id, label }: { id: number; label: string }) {
  const dep = useDeployment(id)
  return (
    <QueryView query={dep}>
      {(d) => (
        <Link to={`/deployments/${d.id}`} className="block rounded-lg border border-slate-200 p-3 hover:bg-slate-50">
          <div className="flex items-center justify-between gap-2">
            <span className="text-sm font-medium text-slate-800">{label}</span>
            <StatusBadge status={d.status} />
          </div>
          <p className="mt-1 text-xs text-slate-500">
            {d.environment} · {d.gitops_revision ? `GitOps ${shortSha(d.gitops_revision)} · ` : ''}
            {timeAgo(d.created_at)}
          </p>
          {d.message && <p className="mt-1 text-sm text-slate-600">{d.message}</p>}
        </Link>
      )}
    </QueryView>
  )
}

function Tiles({ o }: { o: Overview }) {
  const rate = o.runs.success_rate
  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      <StatTile label={`Runs (${o.window_days} days)`} value={o.runs.total} hint={`${o.runs.github} GitHub · ${o.runs.local} local`} />
      <StatTile
        label="Success rate"
        value={percent(rate)}
        tone={rate === null ? 'default' : rate >= 80 ? 'good' : rate >= 50 ? 'warn' : 'bad'}
        hint="completed runs"
      />
      <StatTile label="Median duration" value={formatDuration(o.runs.median_duration_seconds)} hint="per completed run" />
      <StatTile
        label="Open errors"
        value={o.open_errors}
        tone={o.open_errors ? 'bad' : 'good'}
        hint={<Link to="/errors" className="text-sky-700 hover:underline">View logs & errors</Link>}
      />
    </div>
  )
}

export function OverviewPage() {
  const overview = useOverview()
  return (
    <>
      <PageHeader title="Overview" subtitle="Every figure here is computed from records the backend has stored." />
      <QueryView query={overview}>
        {(o) => (
          <div className="space-y-6">
            <Tiles o={o} />
            <div className="grid gap-6 lg:grid-cols-3">
              <Card title="Latest pipeline run" className="lg:col-span-2">
                {o.latest_run_id ? (
                  <LatestRun id={o.latest_run_id} />
                ) : (
                  <EmptyState title="No pipeline runs yet">
                    Start a local demonstration run from <Link className="text-sky-700 underline" to="/pipelines">Pipelines</Link>, or
                    connect GitHub on the <Link className="text-sky-700 underline" to="/system">System</Link> page.
                  </EmptyState>
                )}
              </Card>
              <div className="space-y-6">
                <Card title="Deployments">
                  <div className="space-y-3">
                    {o.latest_deployment_id ? (
                      <DeploymentSummary id={o.latest_deployment_id} label="Latest Kubernetes deployment" />
                    ) : (
                      <p className="text-sm text-slate-500">No Kubernetes deployments recorded. They appear once CI updates the GitOps manifests and Argo CD syncs them.</p>
                    )}
                    {o.latest_simulated_deployment_id && (
                      <DeploymentSummary id={o.latest_simulated_deployment_id} label="Latest simulated deployment (local)" />
                    )}
                  </div>
                </Card>
                <Card title="Cluster">
                  <dl className="space-y-2 text-sm">
                    <div className="flex justify-between">
                      <dt className="text-slate-500">Kubernetes</dt>
                      <dd>{o.cluster.kubernetes_available ? <StatusBadge status="healthy" /> : <span className="text-slate-500">not connected</span>}</dd>
                    </div>
                    <div className="flex justify-between">
                      <dt className="text-slate-500">Argo CD sync</dt>
                      <dd>{o.cluster.sync_status ? <StatusBadge status={o.cluster.sync_status} /> : <span className="text-slate-500">—</span>}</dd>
                    </div>
                    <div className="flex justify-between">
                      <dt className="text-slate-500">Argo CD health</dt>
                      <dd>{o.cluster.health_status ? <StatusBadge status={o.cluster.health_status} /> : <span className="text-slate-500">—</span>}</dd>
                    </div>
                  </dl>
                  <Link to="/cluster" className="mt-3 inline-block text-sm text-sky-700 hover:underline">
                    Cluster details
                  </Link>
                </Card>
              </div>
            </div>
            <div className="grid gap-6 lg:grid-cols-2">
              <Card title="Latest test results">
                {o.latest_tests.length ? (
                  <ul className="space-y-2">
                    {o.latest_tests.map((t) => (
                      <li key={t.component} className="flex items-center justify-between text-sm">
                        <span className="font-medium capitalize text-slate-800">{t.component}</span>
                        <span className="text-slate-600">
                          {t.passed}/{t.total} passed{t.failed ? `, ${t.failed} failed` : ''} · coverage {percent(t.coverage_pct, 1)}
                        </span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <EmptyState title="No test reports yet" />
                )}
              </Card>
              <Card title="Delivery performance (Kubernetes deployments only)">
                {o.delivery.deployments ? (
                  <dl className="grid grid-cols-2 gap-3 text-sm">
                    <div>
                      <dt className="text-slate-500">Deployments / week</dt>
                      <dd className="text-lg font-semibold">{o.delivery.deployments_per_week ?? '—'}</dd>
                    </div>
                    <div>
                      <dt className="text-slate-500">Median lead time</dt>
                      <dd className="text-lg font-semibold">
                        {o.delivery.median_lead_time_minutes === null ? '—' : formatDuration(o.delivery.median_lead_time_minutes * 60)}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-slate-500">Change failure rate</dt>
                      <dd className="text-lg font-semibold">{percent(o.delivery.change_failure_rate)}</dd>
                    </div>
                    <div>
                      <dt className="text-slate-500">Recorded</dt>
                      <dd className="text-lg font-semibold">{o.delivery.deployments}</dd>
                    </div>
                  </dl>
                ) : (
                  <p className="text-sm text-slate-500">
                    Calculated only from real Kubernetes deployments; simulated local deployments never count. Nothing to show yet.
                  </p>
                )}
              </Card>
            </div>
          </div>
        )}
      </QueryView>
    </>
  )
}
