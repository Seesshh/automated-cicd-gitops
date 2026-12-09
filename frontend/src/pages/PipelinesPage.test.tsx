import { describe, expect, it } from 'vitest'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { PipelinesPage } from './PipelinesPage'
import { emptyPage, mockApi, renderPage } from '../test/utils'

const system = {
  version: '0.1.0', git_sha: 'unknown', environment: 'local', database: 'sqlite', background_jobs: true, admin_token_required: false,
  local_pipeline: { enabled: true, docker_cli_found: false, node_found: true, frontend_dependencies_installed: true },
  github: { repository: null, workflow_file: 'ci.yml', token_configured: false, webhook_secret_configured: false, polling: false },
  kubernetes: { mode: 'auto', namespace: 'pipeline-dashboard', argocd_namespace: 'argocd', argocd_app: 'pipeline-dashboard', argocd_webhook_configured: false },
  collectors: [],
}

const run = {
  id: 3, source: 'github', external_id: '555', run_number: 12, run_attempt: 1, workflow_name: 'ci', event: 'push', branch: 'main',
  commit_sha: '1234567890', commit_message: 'Fix flaky test\n\nbody', actor: 'dev', status: 'completed', conclusion: 'failure',
  html_url: 'https://github.com/x', report_status: 'ingested', created_at: new Date().toISOString(), started_at: null,
  completed_at: null, duration_seconds: 95,
}

describe('PipelinesPage', () => {
  it('lists runs from the API', async () => {
    mockApi({ '/api/v1/system/status': system, '/api/v1/runs': { items: [run], page: 1, per_page: 20, total: 1 } })
    renderPage(<PipelinesPage />)
    expect(await screen.findByText('GitHub #12')).toBeInTheDocument()
    expect(screen.getByText('Fix flaky test')).toBeInTheDocument()
    expect(screen.getByText('Failure', { selector: 'span' })).toBeInTheDocument()
    expect(screen.getByText('1m 35s')).toBeInTheDocument()
  })

  it('shows an empty state and disables GitHub sync when unconfigured', async () => {
    mockApi({ '/api/v1/system/status': system, '/api/v1/runs': emptyPage })
    renderPage(<PipelinesPage />)
    expect(await screen.findByText('No runs match')).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: 'Sync from GitHub now' })).toBeDisabled()
  })

  it('starts a local run and reports a conflict', async () => {
    const { calls } = mockApi({
      '/api/v1/system/status': system,
      '/api/v1/runs': emptyPage,
      '/api/v1/pipelines/local': () => ({ status: 409, body: { detail: 'A local pipeline run is already in progress.' } }),
    })
    renderPage(<PipelinesPage />)
    const user = userEvent.setup()
    await user.click(await screen.findByLabelText(/Build Docker images/))
    await user.click(screen.getByRole('button', { name: 'Run local pipeline' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('already in progress')
    const post = calls.find((c) => c.init?.method === 'POST')!
    expect(JSON.parse(String(post.init!.body))).toEqual({ include_docker: false, include_frontend: true })
  })
})
