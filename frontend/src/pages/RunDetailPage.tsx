import { Link, useParams } from 'react-router-dom'
import { useRun, useRunImages, useRunQuality, useRunTests } from '../api/queries'
import { PageHeader } from '../components/Layout'
import { StageTimeline } from '../components/StageTimeline'
import { Card, EmptyState, ErrorState, Mono, QueryView, StatusBadge } from '../components/ui'
import { formatBytes, formatDateTime, formatDuration, percent, runState, shortSha } from '../lib/format'

function Tests({ runId }: { runId: number }) {
  const tests = useRunTests(runId)
  return (
    <Card title="Test results">
      <QueryView query={tests} isEmpty={(d) => d.length === 0} empty={<EmptyState title="No test report for this run (yet)" />}>
        {(reports) => (
          <div className="space-y-4">
            {reports.map((r) => {
              const failing = r.cases.filter((c) => c.status === 'failed' || c.status === 'error')
              return (
                <div key={r.id}>
                  <p className="text-sm">
                    <span className="font-medium capitalize">{r.component}</span> ({r.framework}): {r.passed}/{r.total} passed
                    {r.failed + r.errors ? <span className="text-rose-700">, {r.failed + r.errors} failed</span> : null}
                    {r.skipped ? `, ${r.skipped} skipped` : ''} · {formatDuration(r.duration_ms / 1000)} · coverage {percent(r.coverage_pct, 1)}
                  </p>
                  {failing.length > 0 && (
                    <ul className="mt-2 space-y-2">
                      {failing.map((c) => (
                        <li key={c.id} className="rounded-md border border-rose-200 bg-rose-50 p-2 text-sm">
                          <p className="font-medium text-rose-800">
                            {c.suite} › {c.name}
                          </p>
                          {c.message && <pre className="mt-1 whitespace-pre-wrap font-mono text-xs text-rose-900">{c.message}</pre>}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )
            })}
          </div>
        )}
      </QueryView>
    </Card>
  )
}

function Quality({ runId }: { runId: number }) {
  const quality = useRunQuality(runId)
  return (
    <Card title="Code quality">
      <QueryView query={quality} isEmpty={(d) => d.length === 0} empty={<EmptyState title="No lint report for this run (yet)" />}>
        {(reports) => (
          <div className="space-y-3">
            {reports.map((q) => (
              <div key={q.id}>
                <p className="text-sm">
                  <span className="font-medium capitalize">{q.component}</span> · {q.tool}:{' '}
                  {q.error_count === 0 && q.warning_count === 0 ? (
                    <span className="text-emerald-700">clean</span>
                  ) : (
                    <span>
                      {q.error_count} error(s), {q.warning_count} warning(s)
                    </span>
                  )}
                </p>
                {q.issues.length > 0 && (
                  <ul className="mt-1 space-y-1 text-xs">
                    {q.issues.slice(0, 20).map((i, n) => (
                      <li key={n} className="font-mono text-slate-700">
                        <span className={i.severity === 'error' ? 'text-rose-700' : 'text-amber-700'}>{i.rule ?? i.severity}</span> {i.file}
                        {i.line ? `:${i.line}` : ''} — {i.message}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            ))}
          </div>
        )}
      </QueryView>
    </Card>
  )
}

function Images({ runId }: { runId: number }) {
  const images = useRunImages(runId)
  return (
    <Card title="Docker images">
      <QueryView query={images} isEmpty={(d) => d.length === 0} empty={<p className="text-sm text-slate-500">No images were built by this run.</p>}>
        {(rows) => (
          <ul className="space-y-2 text-sm">
            {rows.map((i) => (
              <li key={i.id}>
                <Mono>
                  {i.repository}:{i.tag}
                </Mono>{' '}
                <span className="text-slate-500">
                  {formatBytes(i.size_bytes)} · {i.platforms.join(', ') || 'platform unknown'} · {i.pushed ? 'pushed' : 'not pushed'}
                </span>
              </li>
            ))}
          </ul>
        )}
      </QueryView>
    </Card>
  )
}

export function RunDetailPage() {
  const runId = Number(useParams().runId)
  const run = useRun(runId)
  if (!Number.isInteger(runId) || runId <= 0) return <ErrorState error={new Error('Invalid run id')} />

  return (
    <QueryView query={run}>
      {(r) => (
        <>
          <PageHeader
            title={r.source === 'github' ? `GitHub run #${r.run_number ?? r.external_id}` : `Local run #${r.id}`}
            subtitle={r.workflow_name}
            actions={
              r.html_url ? (
                <a href={r.html_url} target="_blank" rel="noreferrer" className="btn-secondary">
                  Open on GitHub
                </a>
              ) : (
                <Link to="/pipelines" className="btn-secondary">
                  All runs
                </Link>
              )
            }
          />
          <div className="grid gap-6 lg:grid-cols-3">
            <div className="space-y-6 lg:col-span-2">
              <Card title="Stages" actions={<StatusBadge status={runState(r)} />}>
                <StageTimeline stages={r.stages} />
              </Card>
              <Tests runId={r.id} />
            </div>
            <div className="space-y-6">
              <Card title="Details">
                <dl className="space-y-2 text-sm">
                  {[
                    ['Source', r.source === 'github' ? 'GitHub Actions' : 'Local demonstration'],
                    ['Commit', `${shortSha(r.commit_sha)} ${r.commit_message?.split('\n')[0] ?? ''}`],
                    ['Branch', r.branch ?? '—'],
                    ['Trigger', `${r.event}${r.actor ? ` by ${r.actor}` : ''}`],
                    ['Started', formatDateTime(r.started_at)],
                    ['Duration', formatDuration(r.duration_seconds)],
                    ['Report', r.report_status],
                  ].map(([k, v]) => (
                    <div key={k} className="flex justify-between gap-3">
                      <dt className="text-slate-500">{k}</dt>
                      <dd className="text-right text-slate-800">{v}</dd>
                    </div>
                  ))}
                </dl>
              </Card>
              <Quality runId={r.id} />
              <Images runId={r.id} />
            </div>
          </div>
        </>
      )}
    </QueryView>
  )
}
