import { ApiError } from '../api/client'
import { useCluster, useRefreshCluster } from '../api/queries'
import type { ArgoData, KubernetesData, Snapshot } from '../api/types'
import { PageHeader } from '../components/Layout'
import { Card, EmptyState, Mono, QueryView, StatusBadge } from '../components/ui'
import { shortSha, timeAgo } from '../lib/format'

function NotConnected({ snapshot, what }: { snapshot: Snapshot<unknown> | null; what: string }) {
  return (
    <EmptyState title={`${what} not connected`}>
      <p>{snapshot?.error ?? 'The backend has not polled the cluster yet.'}</p>
      <p className="mt-2">
        Nothing on this page is simulated: it only shows what the Kubernetes API reports. See <Mono>deploy/README.md</Mono> to start
        Minikube and Argo CD.
      </p>
    </EmptyState>
  )
}

function Kubernetes({ snap }: { snap: Snapshot<KubernetesData> }) {
  const d = snap.data
  if (!d.namespace_exists) return <EmptyState title="Namespace not found">The cluster is reachable, but the namespace has not been created yet. Argo CD creates it on first sync.</EmptyState>
  return (
    <div className="space-y-5">
      <div className="overflow-x-auto">
        <table className="min-w-full text-sm">
          <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
            <tr>
              <th className="py-2 pr-4">Workload</th>
              <th className="py-2 pr-4">Ready</th>
              <th className="py-2 pr-4">Up to date</th>
              <th className="py-2 pr-4">Image</th>
              <th className="py-2">Rollout</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {(d.workloads ?? []).map((w) => (
              <tr key={`${w.kind}/${w.name}`}>
                <td className="py-2 pr-4">
                  <span className="font-medium">{w.name}</span> <span className="text-xs text-slate-500">{w.kind}</span>
                </td>
                <td className={`py-2 pr-4 ${w.ready >= w.desired ? 'text-emerald-700' : 'text-amber-700'}`}>
                  {w.ready}/{w.desired}
                </td>
                <td className="py-2 pr-4">{w.updated}</td>
                <td className="max-w-xs truncate py-2 pr-4 font-mono text-xs" title={w.images.join(', ')}>
                  {w.images.join(', ')}
                </td>
                <td className="py-2 text-slate-600">{w.progress_reason ?? '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {(d.hpas ?? []).length > 0 && (
        <div>
          <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">Autoscaling</h3>
          {(d.hpas ?? []).map((h) => (
            <p key={h.name} className="text-sm">
              {h.target}: {h.current ?? '?'} replicas (min {h.min}, max {h.max}) · CPU {h.cpu_utilisation ?? '?'}%
            </p>
          ))}
        </div>
      )}
      <div>
        <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">Pods</h3>
        <ul className="grid gap-2 sm:grid-cols-2">
          {(d.pods ?? []).map((p) => (
            <li key={p.name} className="rounded-md border border-slate-200 px-3 py-2 text-sm">
              <div className="flex items-center justify-between gap-2">
                <span className="truncate font-mono text-xs">{p.name}</span>
                <StatusBadge status={p.ready ? 'healthy' : (p.waiting_reason ?? p.phase)} />
              </div>
              <p className="text-xs text-slate-500">
                {p.phase} · {p.restarts} restart(s) · {timeAgo(p.started_at)}
              </p>
            </li>
          ))}
        </ul>
      </div>
      {(d.events ?? []).length > 0 && (
        <div>
          <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">Warning events</h3>
          <ul className="space-y-1 text-sm">
            {(d.events ?? []).map((e, i) => (
              <li key={i}>
                <span className="font-medium text-amber-800">{e.reason}</span> {e.object} ×{e.count}: {e.message}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}

function ArgoCd({ snap }: { snap: Snapshot<ArgoData> }) {
  const a = snap.data
  return (
    <div className="space-y-4 text-sm">
      <div className="flex flex-wrap gap-2">
        <span>Sync</span> <StatusBadge status={a.sync_status} />
        <span className="ml-2">Health</span> <StatusBadge status={a.health_status} />
        {a.operation_phase && (
          <>
            <span className="ml-2">Last operation</span> <StatusBadge status={a.operation_phase} />
          </>
        )}
      </div>
      <dl className="grid gap-2 sm:grid-cols-2">
        <div>
          <dt className="text-slate-500">Source</dt>
          <dd className="break-all">
            {a.repo_url} <Mono>{a.path}</Mono> @ {a.target_revision}
          </dd>
        </div>
        <div>
          <dt className="text-slate-500">Synced revision</dt>
          <dd className="font-mono text-xs">{a.revision ?? '—'}</dd>
        </div>
        <div>
          <dt className="text-slate-500">Automated sync</dt>
          <dd>{a.auto_sync ? 'On (prune + self-heal)' : 'Off'}</dd>
        </div>
        <div>
          <dt className="text-slate-500">Reconciled</dt>
          <dd>{timeAgo(a.reconciled_at)}</dd>
        </div>
      </dl>
      {a.operation_message && <p className="text-slate-600">{a.operation_message}</p>}
      {(a.conditions ?? []).map((c, i) => (
        <p key={i} className="rounded bg-amber-50 px-2 py-1 text-amber-800">
          {c.type}: {c.message}
        </p>
      ))}
      <div>
        <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">Resources</h3>
        <ul className="grid gap-1 sm:grid-cols-2">
          {(a.resources ?? []).map((r) => (
            <li key={`${r.kind}/${r.name}`} className="flex items-center justify-between gap-2">
              <span>
                {r.kind}/{r.name}
              </span>
              <span className="flex gap-1">
                {r.status && <StatusBadge status={r.status} />}
                {r.health && <StatusBadge status={r.health} />}
              </span>
            </li>
          ))}
        </ul>
      </div>
      {(a.history ?? []).length > 0 && (
        <div>
          <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">Sync history</h3>
          <ul className="space-y-1">
            {(a.history ?? []).map((h) => (
              <li key={h.id}>
                <span className="font-mono text-xs">{shortSha(h.revision)}</span> · {timeAgo(h.deployed_at)}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}

export function ClusterPage() {
  const cluster = useCluster()
  const refresh = useRefreshCluster()
  return (
    <>
      <PageHeader
        title="Kubernetes & Argo CD"
        subtitle="Read-only view of the live cluster. The backend never changes it; Argo CD does, from Git."
        actions={
          <button type="button" className="btn-secondary" onClick={() => refresh.mutate()} disabled={refresh.isPending}>
            {refresh.isPending ? 'Refreshing…' : 'Refresh now'}
          </button>
        }
      />
      {refresh.isError && (
        <p role="alert" className="mb-4 text-sm text-rose-700">
          {refresh.error instanceof ApiError ? refresh.error.detail : 'Refresh failed.'}
        </p>
      )}
      <QueryView query={cluster}>
        {(c) => (
          <div className="grid gap-6 xl:grid-cols-2">
            <Card
              title={`Kubernetes · namespace ${c.namespace}`}
              actions={c.kubernetes && <span className="text-xs text-slate-500">observed {timeAgo(c.kubernetes.observed_at)}</span>}
            >
              {c.kubernetes?.available ? <Kubernetes snap={c.kubernetes} /> : <NotConnected snapshot={c.kubernetes} what="Kubernetes" />}
            </Card>
            <Card
              title={`Argo CD · application ${c.argocd_app}`}
              actions={c.argocd && <span className="text-xs text-slate-500">observed {timeAgo(c.argocd.observed_at)}</span>}
            >
              {c.argocd?.available ? <ArgoCd snap={c.argocd} /> : <NotConnected snapshot={c.argocd} what="Argo CD" />}
            </Card>
          </div>
        )}
      </QueryView>
    </>
  )
}
