import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError } from '../api/client'
import { useErrors, useUpdateError } from '../api/queries'
import { PageHeader } from '../components/Layout'
import { Card, EmptyState, LogBlock, Pagination, QueryView, Select, StatusBadge } from '../components/ui'
import { formatDateTime, timeAgo } from '../lib/format'

export function ErrorsPage() {
  const [source, setSource] = useState('')
  const [status, setStatus] = useState('open')
  const [page, setPage] = useState(1)
  const [expanded, setExpanded] = useState<number | null>(null)
  const errors = useErrors({ source: source || undefined, status: status || undefined, page })
  const update = useUpdateError()

  return (
    <>
      <PageHeader title="Logs & errors" subtitle="Failed CI jobs, failed local stages, Kubernetes warnings and Argo CD failures, de-duplicated." />
      <Card
        title="Errors"
        actions={
          <div className="flex flex-wrap gap-3">
            <Select
              label="Source"
              value={source}
              onChange={(v) => { setSource(v); setPage(1) }}
              options={[['', 'All'], ['ci', 'CI'], ['local', 'Local runs'], ['kubernetes', 'Kubernetes'], ['argocd', 'Argo CD'], ['webhook', 'Webhooks'], ['system', 'System']]}
            />
            <Select label="Status" value={status} onChange={(v) => { setStatus(v); setPage(1) }} options={[['open', 'Open'], ['resolved', 'Resolved'], ['', 'All']]} />
          </div>
        }
      >
        {update.isError && (
          <p role="alert" className="mb-3 text-sm text-rose-700">
            {update.error instanceof ApiError ? update.error.detail : 'Update failed.'}
          </p>
        )}
        <QueryView query={errors} isEmpty={(d) => d.total === 0} empty={<EmptyState title={status === 'open' ? 'No open errors' : 'No errors match'} />}>
          {(data) => (
            <>
              <ul className="divide-y divide-slate-100">
                {data.items.map((e) => (
                  <li key={e.id} className="py-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <StatusBadge status={e.severity} />
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-600">{e.source}</span>
                      <button type="button" className="text-left text-sm font-medium text-slate-800 hover:underline" onClick={() => setExpanded(expanded === e.id ? null : e.id)}>
                        {e.title}
                      </button>
                      <span className="text-xs text-slate-500">
                        ×{e.occurrences} · last {timeAgo(e.last_seen)}
                      </span>
                      {e.run_id && (
                        <Link className="text-xs text-sky-700 hover:underline" to={`/pipelines/${e.run_id}`}>
                          run #{e.run_id}
                        </Link>
                      )}
                      <button
                        type="button"
                        className="btn-secondary ml-auto !py-0.5 text-xs"
                        disabled={update.isPending}
                        onClick={() => update.mutate({ id: e.id, status: e.status === 'open' ? 'resolved' : 'open' })}
                      >
                        {e.status === 'open' ? 'Resolve' : 'Reopen'}
                      </button>
                    </div>
                    {expanded === e.id && (
                      <div className="mt-2 space-y-1">
                        <p className="text-xs text-slate-500">
                          First seen {formatDateTime(e.first_seen)} · last seen {formatDateTime(e.last_seen)}
                        </p>
                        <LogBlock text={e.message} />
                      </div>
                    )}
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
