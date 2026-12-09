import { describe, expect, it } from 'vitest'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { RunDetailPage } from './RunDetailPage'
import { TestsPage } from './TestsPage'
import { ImagesPage } from './ImagesPage'
import { ErrorsPage } from './ErrorsPage'
import { SystemPage } from './SystemPage'
import { DeploymentDetailPage } from './DeploymentsPage'
import { emptyPage, mockApi, renderPage } from '../test/utils'

const now = new Date().toISOString()

describe('RunDetailPage', () => {
  it('shows stages, failing tests, lint issues and images', async () => {
    mockApi({
      '/api/v1/runs/4': {
        id: 4, source: 'local', external_id: null, run_number: null, run_attempt: 1, workflow_name: 'Local demonstration pipeline',
        event: 'manual', branch: 'main', commit_sha: 'abcdef1234', commit_message: 'Add tests', actor: 'dashboard',
        status: 'completed', conclusion: 'failure', html_url: null, report_status: 'none', created_at: now, started_at: now,
        completed_at: now, duration_seconds: 61, options: {},
        stages: [
          { id: 1, position: 0, key: 'backend-test', name: 'Backend tests (pytest)', status: 'failure', detail: 'pytest failed: 1/2 passed, 1 failed',
            log_excerpt: 'E assert False', html_url: null, started_at: now, completed_at: now, duration_seconds: 4 },
        ],
      },
      '/api/v1/runs/4/tests': [
        { id: 1, run_id: 4, component: 'backend', framework: 'pytest', total: 2, passed: 1, failed: 1, skipped: 0, errors: 0,
          duration_ms: 1200, coverage_pct: 81.5, created_at: now,
          cases: [{ id: 1, suite: 'tests.test_api', name: 'test_broken', status: 'failed', duration_ms: 3, message: 'assert 1 == 2' }] },
      ],
      '/api/v1/runs/4/quality': [
        { id: 1, run_id: 4, component: 'backend', tool: 'ruff', error_count: 1, warning_count: 0, created_at: now,
          issues: [{ file: 'app/x.py', line: 3, rule: 'F401', message: 'unused import', severity: 'error' }] },
      ],
      '/api/v1/runs/4/images': [
        { id: 1, run_id: 4, component: 'backend', repository: 'pipeline-dashboard-backend', tag: 'local-abcdef1', digest: 'sha256:1',
          size_bytes: 150_000_000, platforms: ['linux/amd64'], pushed: false, builder: 'local', vulnerabilities: {}, created_at: now },
      ],
    })
    renderPage(<RunDetailPage />, { path: '/pipelines/:runId', route: '/pipelines/4' })
    expect(await screen.findByText('Local run #4')).toBeInTheDocument()
    expect(screen.getByText('pytest failed: 1/2 passed, 1 failed')).toBeInTheDocument()
    expect(await screen.findByText('tests.test_api › test_broken')).toBeInTheDocument()
    expect(await screen.findByText(/unused import/)).toBeInTheDocument()
    expect(await screen.findByText('pipeline-dashboard-backend:local-abcdef1')).toBeInTheDocument()
    expect(screen.getByText(/not pushed/)).toBeInTheDocument()
  })
})

describe('TestsPage', () => {
  it('charts and tabulates test reports', async () => {
    mockApi({
      '/api/v1/tests/trends': [
        { run_id: 1, component: 'backend', created_at: now, total: 10, passed: 9, failed: 1, skipped: 0, duration_ms: 900, coverage_pct: 80, pass_rate: 90 },
        { run_id: 2, component: 'frontend', created_at: now, total: 5, passed: 5, failed: 0, skipped: 0, duration_ms: 400, coverage_pct: null, pass_rate: 100 },
      ],
    })
    renderPage(<TestsPage />)
    expect(await screen.findByRole('img', { name: 'Test results per run' })).toBeInTheDocument()
    expect(screen.getByText('90.0%')).toBeInTheDocument()
    expect(screen.getByText('#2')).toBeInTheDocument()
  })

  it('has an empty state', async () => {
    mockApi({ '/api/v1/tests/trends': [] })
    renderPage(<TestsPage />)
    expect(await screen.findByText('No test reports yet')).toBeInTheDocument()
  })
})

describe('ImagesPage', () => {
  it('lists pushed CI images with vulnerabilities', async () => {
    mockApi({
      '/api/v1/images': {
        items: [{ id: 9, run_id: 3, component: 'backend', repository: 'ghcr.io/x/pipeline-dashboard-backend', tag: 'sha-abc1234',
          digest: 'sha256:1234567890abcdef1234567890', size_bytes: 60_000_000, platforms: ['linux/amd64', 'linux/arm64'],
          pushed: true, builder: 'ci', vulnerabilities: { critical: 0, high: 2 }, created_at: now }],
        page: 1, per_page: 25, total: 1,
      },
    })
    renderPage(<ImagesPage />)
    expect(await screen.findByText('ghcr.io/x/pipeline-dashboard-backend:sha-abc1234')).toBeInTheDocument()
    expect(screen.getByText('linux/amd64, linux/arm64')).toBeInTheDocument()
    expect(screen.getByText('0 critical, 2 high')).toBeInTheDocument()
  })
})

describe('ErrorsPage', () => {
  it('expands an error and resolves it', async () => {
    const { calls } = mockApi({
      '/api/v1/errors': {
        items: [{ id: 5, source: 'ci', severity: 'error', title: 'CI job failed: backend-test', message: '##[error]exit 1', context: {},
          run_id: 2, occurrences: 2, status: 'open', first_seen: now, last_seen: now }],
        page: 1, per_page: 25, total: 1,
      },
      '/api/v1/errors/5': { id: 5, status: 'resolved' },
    })
    renderPage(<ErrorsPage />)
    const user = userEvent.setup()
    await user.click(await screen.findByText('CI job failed: backend-test'))
    expect(screen.getByText('##[error]exit 1')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Resolve' }))
    const patch = calls.find((c) => c.init?.method === 'PATCH')!
    expect(JSON.parse(String(patch.init!.body))).toEqual({ status: 'resolved' })
  })

  it('has an empty state', async () => {
    mockApi({ '/api/v1/errors': emptyPage })
    renderPage(<ErrorsPage />)
    expect(await screen.findByText('No open errors')).toBeInTheDocument()
  })
})

describe('SystemPage', () => {
  it('shows what needs configuring', async () => {
    mockApi({
      '/api/v1/system/status': {
        version: '0.1.0', git_sha: 'unknown', environment: 'local', database: 'sqlite', background_jobs: true, admin_token_required: false,
        local_pipeline: { enabled: true, docker_cli_found: false, node_found: true, frontend_dependencies_installed: true },
        github: { repository: null, workflow_file: 'ci.yml', token_configured: false, webhook_secret_configured: false, polling: false },
        kubernetes: { mode: 'auto', namespace: 'pipeline-dashboard', argocd_namespace: 'argocd', argocd_app: 'pipeline-dashboard', argocd_webhook_configured: false },
        collectors: [{ name: 'cluster', last_success_at: null, last_error_at: now, last_error: 'No Kubernetes configuration found', details: {} }],
      },
    })
    renderPage(<SystemPage />)
    expect(await screen.findByText('set GITHUB_OWNER and GITHUB_REPO')).toBeInTheDocument()
    expect(screen.getByText('not found: image builds are skipped')).toBeInTheDocument()
    expect(screen.getByText('No Kubernetes configuration found')).toBeInTheDocument()
  })
})

describe('DeploymentDetailPage', () => {
  it('shows the event timeline', async () => {
    mockApi({
      '/api/v1/deployments/3': {
        id: 3, run_id: 8, environment: 'minikube', target: 'kubernetes', status: 'healthy', images: { backend: 'ghcr.io/x/b@sha256:1' },
        gitops_revision: 'feedc0ffee', message: 'Argo CD reports Synced and Healthy.', created_at: now, updated_at: now, finished_at: now,
        events: [{ id: 1, source: 'argocd', type: 'status.healthy', message: 'Argo CD reports Synced and Healthy.', occurred_at: now }],
      },
    })
    renderPage(<DeploymentDetailPage />, { path: '/deployments/:deploymentId', route: '/deployments/3' })
    expect(await screen.findByText('Deployment #3')).toBeInTheDocument()
    expect(screen.getAllByText('Argo CD reports Synced and Healthy.').length).toBe(2)
    expect(screen.getByText('ghcr.io/x/b@sha256:1')).toBeInTheDocument()
  })
})
