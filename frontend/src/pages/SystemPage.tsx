import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { useSystemStatus } from '../api/queries'
import { PageHeader } from '../components/Layout'
import { Card, Mono, QueryView, StatusBadge } from '../components/ui'
import { timeAgo } from '../lib/format'

function Row({ label, ok, children }: { label: string; ok: boolean | null; children: ReactNode }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-2 py-2">
      <dt className="text-sm text-slate-600">{label}</dt>
      <dd className="flex items-center gap-2 text-right text-sm text-slate-800">
        {children}
        {ok !== null && <StatusBadge status={ok ? 'success' : 'warning'} />}
      </dd>
    </div>
  )
}

export function SystemPage() {
  const status = useSystemStatus()
  return (
    <>
      <PageHeader title="System" subtitle="What is configured, and what needs external setup before it shows data." />
      <QueryView query={status}>
        {(s) => (
          <div className="grid gap-6 lg:grid-cols-2">
            <Card title="Backend">
              <dl className="divide-y divide-slate-100">
                <Row label="Version" ok={null}>
                  {s.version} · <Mono>{s.git_sha.slice(0, 12)}</Mono>
                </Row>
                <Row label="Environment" ok={null}>
                  {s.environment}
                </Row>
                <Row label="Database" ok={null}>
                  {s.database}
                </Row>
                <Row label="Background jobs in this process" ok={null}>
                  {s.background_jobs ? 'running' : 'off (separate worker)'}
                </Row>
                <Row label="Admin token required" ok={null}>
                  {s.admin_token_required ? 'yes' : 'no'}
                </Row>
              </dl>
            </Card>
            <Card title="Local demonstration pipeline">
              <dl className="divide-y divide-slate-100">
                <Row label="Enabled" ok={s.local_pipeline.enabled}>
                  {s.local_pipeline.enabled ? 'yes' : 'no'}
                </Row>
                <Row label="Docker CLI" ok={s.local_pipeline.docker_cli_found}>
                  {s.local_pipeline.docker_cli_found ? 'found' : 'not found: image builds are skipped'}
                </Row>
                <Row label="Node.js" ok={s.local_pipeline.node_found}>
                  {s.local_pipeline.node_found ? 'found' : 'not found'}
                </Row>
                <Row label="Frontend dependencies" ok={s.local_pipeline.frontend_dependencies_installed}>
                  {s.local_pipeline.frontend_dependencies_installed ? 'installed' : 'run ./frontend.sh once'}
                </Row>
              </dl>
            </Card>
            <Card title="GitHub Actions">
              <dl className="divide-y divide-slate-100">
                <Row label="Repository" ok={Boolean(s.github.repository)}>
                  {s.github.repository ?? 'set GITHUB_OWNER and GITHUB_REPO'}
                </Row>
                <Row label="Workflow" ok={null}>
                  <Mono>{s.github.workflow_file}</Mono>
                </Row>
                <Row label="API token (polling, reports, logs)" ok={s.github.token_configured}>
                  {s.github.token_configured ? 'configured' : 'set GITHUB_TOKEN'}
                </Row>
                <Row label="Webhook secret" ok={s.github.webhook_secret_configured}>
                  {s.github.webhook_secret_configured ? 'configured' : 'set GITHUB_WEBHOOK_SECRET'}
                </Row>
                <Row label="Polling" ok={null}>
                  {s.github.polling ? 'on' : 'off'}
                </Row>
              </dl>
            </Card>
            <Card title="Kubernetes & Argo CD">
              <dl className="divide-y divide-slate-100">
                <Row label="Integration" ok={null}>
                  KUBERNETES_ENABLED={s.kubernetes.mode}
                </Row>
                <Row label="Namespace" ok={null}>
                  <Mono>{s.kubernetes.namespace}</Mono>
                </Row>
                <Row label="Argo CD application" ok={null}>
                  <Mono>
                    {s.kubernetes.argocd_namespace}/{s.kubernetes.argocd_app}
                  </Mono>
                </Row>
                <Row label="Argo CD notifications token" ok={s.kubernetes.argocd_webhook_configured}>
                  {s.kubernetes.argocd_webhook_configured ? 'configured' : 'not set'}
                </Row>
              </dl>
              <Link to="/cluster" className="mt-2 inline-block text-sm text-sky-700 hover:underline">
                Live cluster status
              </Link>
            </Card>
            <Card title="Collectors" className="lg:col-span-2">
              {s.collectors.length ? (
                <ul className="divide-y divide-slate-100 text-sm">
                  {s.collectors.map((c) => (
                    <li key={c.name} className="flex flex-wrap items-center justify-between gap-2 py-2">
                      <span className="font-medium">{c.name}</span>
                      <span className="text-slate-600">
                        last success {timeAgo(c.last_success_at)}
                        {typeof c.details.rate_limit_remaining === 'number' && ` · GitHub quota left ${c.details.rate_limit_remaining}`}
                      </span>
                      {c.last_error && <p className="w-full text-xs text-rose-700">{c.last_error}</p>}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-sm text-slate-500">No collector has run yet.</p>
              )}
            </Card>
          </div>
        )}
      </QueryView>
    </>
  )
}
