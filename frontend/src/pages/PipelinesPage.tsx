import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ApiError } from '../api/client'
import { useGitHubSync, useRuns, useSystemStatus, useTriggerLocalPipeline } from '../api/queries'
import { PageHeader } from '../components/Layout'
import { Card, EmptyState, Pagination, QueryView, Select, StatusBadge } from '../components/ui'
import { formatDuration, runState, shortSha, timeAgo } from '../lib/format'

function TriggerPanel() {
  const navigate = useNavigate()
  const system = useSystemStatus()
  const trigger = useTriggerLocalPipeline()
  const sync = useGitHubSync()
  const [docker, setDocker] = useState(true)
  const [frontend, setFrontend] = useState(true)
  const local = system.data?.local_pipeline
  const github = system.data?.github

  return (
    <Card title="Run a pipeline">
      <div className="grid gap-4 md:grid-cols-2">
        <div>
          <p className="text-sm text-slate-600">
            The local demonstration pipeline runs the real gates on this machine: Ruff, pytest, ESLint, Vitest, and a Docker build
            when Docker is available. It never pushes images, and its deployment is recorded as <StatusBadge status="simulated" />.
          </p>
          <div className="mt-3 flex flex-wrap gap-4 text-sm text-slate-700">
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={docker} onChange={(e) => setDocker(e.target.checked)} />
              Build Docker images {local && !local.docker_cli_found && <span className="text-slate-400">(Docker CLI not found)</span>}
            </label>
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={frontend} onChange={(e) => setFrontend(e.target.checked)} />
              Include frontend {local && !local.frontend_dependencies_installed && <span className="text-slate-400">(run ./frontend.sh once)</span>}
            </label>
          </div>
          <button
            type="button"
            className="btn-primary mt-3"
            disabled={trigger.isPending || local?.enabled === false}
            onClick={() =>
              trigger.mutate(
                { include_docker: docker, include_frontend: frontend },
                { onSuccess: (res) => res.run_id && navigate(`/pipelines/${res.run_id}`) },
              )
            }
          >
            {trigger.isPending ? 'Starting…' : 'Run local pipeline'}
          </button>
          {local?.enabled === false && <p className="mt-2 text-sm text-slate-500">Disabled in this environment (LOCAL_PIPELINE_ENABLED=false).</p>}
          {trigger.isError && (
            <p role="alert" className="mt-2 text-sm text-rose-700">
              {trigger.error instanceof ApiError ? trigger.error.detail : 'Could not start the run.'}
            </p>
          )}
        </div>
        <div className="border-t border-slate-100 pt-4 md:border-l md:border-t-0 md:pl-4 md:pt-0">
          <p className="text-sm text-slate-600">
            GitHub Actions runs arrive by webhook and by polling
            {github?.repository ? (
              <>
                {' '}from <span className="font-medium">{github.repository}</span>.
              </>
            ) : (
              '. Configure GITHUB_OWNER, GITHUB_REPO and GITHUB_TOKEN in .env to enable it.'
            )}
          </p>
          <button
            type="button"
            className="btn-secondary mt-3"
            disabled={!github?.token_configured || !github?.repository || sync.isPending}
            onClick={() => sync.mutate()}
          >
            {sync.isPending ? 'Syncing…' : 'Sync from GitHub now'}
          </button>
          {sync.isSuccess && <p className="mt-2 text-sm text-emerald-700">{sync.data.detail}</p>}
          {sync.isError && <p role="alert" className="mt-2 text-sm text-rose-700">{sync.error instanceof ApiError ? sync.error.detail : 'Sync failed.'}</p>}
        </div>
      </div>
    </Card>
  )
}

export function PipelinesPage() {
  const [source, setSource] = useState('')
  const [conclusion, setConclusion] = useState('')
  const [page, setPage] = useState(1)
  const runs = useRuns({ source: source || undefined, conclusion: conclusion || undefined, page })

  return (
    <>
      <PageHeader title="Pipelines" subtitle="Build history from GitHub Actions and local demonstration runs." />
      <div className="space-y-6">
        <TriggerPanel />
        <Card
          title="Build history"
          actions={
            <div className="flex flex-wrap gap-3">
              <Select label="Source" value={source} onChange={(v) => { setSource(v); setPage(1) }} options={[['', 'All'], ['github', 'GitHub Actions'], ['local', 'Local']]} />
              <Select
                label="Result"
                value={conclusion}
                onChange={(v) => { setConclusion(v); setPage(1) }}
                options={[['', 'Any'], ['success', 'Success'], ['failure', 'Failure'], ['cancelled', 'Cancelled']]}
              />
            </div>
          }
        >
          <QueryView query={runs} isEmpty={(d) => d.total === 0} empty={<EmptyState title="No runs match">Trigger a local run above, or push to GitHub.</EmptyState>}>
            {(data) => (
              <>
                <div className="overflow-x-auto">
                  <table className="min-w-full text-sm">
                    <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
                      <tr>
                        <th className="py-2 pr-4">Run</th>
                        <th className="py-2 pr-4">Result</th>
                        <th className="py-2 pr-4">Commit</th>
                        <th className="py-2 pr-4">Trigger</th>
                        <th className="py-2 pr-4">Duration</th>
                        <th className="py-2">Started</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {data.items.map((r) => (
                        <tr key={r.id} className="hover:bg-slate-50">
                          <td className="py-2 pr-4">
                            <Link to={`/pipelines/${r.id}`} className="font-medium text-sky-700 hover:underline">
                              {r.source === 'github' ? `GitHub #${r.run_number ?? r.external_id}` : `Local #${r.id}`}
                            </Link>
                            <div className="text-xs text-slate-500">{r.workflow_name}</div>
                          </td>
                          <td className="py-2 pr-4">
                            <StatusBadge status={runState(r)} />
                          </td>
                          <td className="max-w-xs py-2 pr-4">
                            <span className="font-mono text-xs">{shortSha(r.commit_sha)}</span>{' '}
                            <span className="text-slate-600">{r.commit_message?.split('\n')[0]}</span>
                          </td>
                          <td className="py-2 pr-4 text-slate-600">
                            {r.event}
                            {r.branch ? ` · ${r.branch}` : ''}
                          </td>
                          <td className="py-2 pr-4 text-slate-600">{formatDuration(r.duration_seconds)}</td>
                          <td className="py-2 text-slate-600">{timeAgo(r.created_at)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <Pagination page={data.page} perPage={data.per_page} total={data.total} onPage={setPage} />
              </>
            )}
          </QueryView>
        </Card>
      </div>
    </>
  )
}
