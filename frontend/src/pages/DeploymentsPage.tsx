import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useDeployment, useDeployments } from '../api/queries'
import type { Deployment } from '../api/types'
import { PageHeader } from '../components/Layout'
import { Card, EmptyState, Mono, Pagination, QueryView, Select, StatusBadge } from '../components/ui'
import { formatDateTime, shortSha, timeAgo } from '../lib/format'

export function TargetLabel({ dep }: { dep: Pick<Deployment, 'target'> }) {
  return dep.target === 'simulated' ? (
    <span className="rounded bg-violet-100 px-1.5 py-0.5 text-xs font-semibold uppercase tracking-wide text-violet-800">Simulated · no cluster</span>
  ) : (
    <span className="rounded bg-sky-100 px-1.5 py-0.5 text-xs font-semibold uppercase tracking-wide text-sky-800">Kubernetes</span>
  )
}

export function DeploymentsPage() {
  const [target, setTarget] = useState('')
  const [page, setPage] = useState(1)
  const deployments = useDeployments({ target: target || undefined, page })

  return (
    <>
      <PageHeader
        title="Deployments"
        subtitle="Kubernetes deployments are confirmed by Argo CD and the cluster. Local runs record simulated deployments, which never change a cluster."
      />
      <Card
        title="Deployment history"
        actions={
          <Select label="Target" value={target} onChange={(v) => { setTarget(v); setPage(1) }} options={[['', 'All'], ['kubernetes', 'Kubernetes'], ['simulated', 'Simulated']]} />
        }
      >
        <QueryView query={deployments} isEmpty={(d) => d.total === 0} empty={<EmptyState title="No deployments recorded" />}>
          {(data) => (
            <>
              <ul className="divide-y divide-slate-100">
                {data.items.map((d) => (
                  <li key={d.id} className="flex flex-wrap items-center gap-3 py-3">
                    <Link to={`/deployments/${d.id}`} className="font-medium text-sky-700 hover:underline">
                      Deployment #{d.id}
                    </Link>
                    <TargetLabel dep={d} />
                    <StatusBadge status={d.status} />
                    <span className="text-sm text-slate-500">
                      {d.environment}
                      {d.gitops_revision ? ` · GitOps ${shortSha(d.gitops_revision)}` : ''} · {timeAgo(d.created_at)}
                    </span>
                    {d.message && <p className="w-full text-sm text-slate-600">{d.message}</p>}
                  </li>
                ))}
              </ul>
              <Pagination page={data.page} perPage={data.per_page} total={data.total} onPage={setPage} />
            </>
          )}
        </QueryView>
      </Card>
    </>
  )
}

export function DeploymentDetailPage() {
  const id = Number(useParams().deploymentId)
  const dep = useDeployment(id)
  return (
    <QueryView query={dep}>
      {(d) => (
        <>
          <PageHeader title={`Deployment #${d.id}`} subtitle={d.environment} actions={<Link to="/deployments" className="btn-secondary">All deployments</Link>} />
          <div className="grid gap-6 lg:grid-cols-3">
            <Card title="Timeline" className="lg:col-span-2">
              {d.events.length ? (
                <ol className="space-y-3 border-l border-slate-200 pl-4">
                  {d.events.map((e) => (
                    <li key={e.id}>
                      <p className="text-xs text-slate-500">
                        {formatDateTime(e.occurred_at)} · {e.source} · {e.type}
                      </p>
                      <p className="text-sm text-slate-800">{e.message}</p>
                    </li>
                  ))}
                </ol>
              ) : (
                <EmptyState title="No events yet" />
              )}
            </Card>
            <Card title="Summary">
              <div className="mb-3 flex flex-wrap gap-2">
                <TargetLabel dep={d} />
                <StatusBadge status={d.status} />
              </div>
              {d.message && <p className="mb-3 text-sm text-slate-700">{d.message}</p>}
              <dl className="space-y-2 text-sm">
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-500">Run</dt>
                  <dd>{d.run_id ? <Link className="text-sky-700 hover:underline" to={`/pipelines/${d.run_id}`}>#{d.run_id}</Link> : '—'}</dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-500">GitOps revision</dt>
                  <dd className="font-mono text-xs">{d.gitops_revision ?? '—'}</dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-500">Finished</dt>
                  <dd>{formatDateTime(d.finished_at)}</dd>
                </div>
              </dl>
              <h3 className="mt-4 text-xs font-semibold uppercase tracking-wide text-slate-500">Images</h3>
              {Object.keys(d.images).length ? (
                <ul className="mt-1 space-y-1">
                  {Object.entries(d.images).map(([k, v]) => (
                    <li key={k} className="break-all text-sm">
                      <span className="capitalize text-slate-600">{k}:</span> <Mono>{v}</Mono>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-1 text-sm text-slate-500">None recorded.</p>
              )}
            </Card>
          </div>
        </>
      )}
    </QueryView>
  )
}
