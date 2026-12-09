import { describe, expect, it } from 'vitest'
import { screen } from '@testing-library/react'
import { OverviewPage } from './OverviewPage'
import { mockApi, renderPage } from '../test/utils'
import type { Overview } from '../api/types'

const emptyOverview: Overview = {
  window_days: 30,
  runs: { total: 0, local: 0, github: 0, in_progress: 0, success_rate: null, median_duration_seconds: null },
  latest_run_id: null,
  latest_tests: [],
  latest_deployment_id: null,
  latest_simulated_deployment_id: null,
  delivery: { deployments: 0, deployments_per_week: null, median_lead_time_minutes: null, change_failure_rate: null },
  cluster: { kubernetes_available: false, argocd_available: false, sync_status: null, health_status: null, observed_at: null },
  open_errors: 0,
}

describe('OverviewPage', () => {
  it('shows empty states, not invented numbers, for a fresh database', async () => {
    mockApi({ '/api/v1/overview': emptyOverview })
    renderPage(<OverviewPage />)
    expect(await screen.findByText('No pipeline runs yet')).toBeInTheDocument()
    expect(screen.getByText('No test reports yet')).toBeInTheDocument()
    expect(screen.getByText('not connected')).toBeInTheDocument()
    expect(screen.getAllByText('—').length).toBeGreaterThan(0)
  })

  it('renders figures and the latest run from the API', async () => {
    mockApi({
      '/api/v1/overview': {
        ...emptyOverview,
        runs: { ...emptyOverview.runs, total: 4, github: 3, local: 1, success_rate: 75, median_duration_seconds: 250 },
        latest_run_id: 7,
        latest_tests: [{ component: 'backend', total: 38, passed: 38, failed: 0, coverage_pct: 85.2, run_id: 7 }],
        open_errors: 2,
      },
      '/api/v1/runs/7': {
        id: 7, source: 'local', external_id: null, run_number: null, run_attempt: 1, workflow_name: 'Local', event: 'manual',
        branch: 'main', commit_sha: 'abcdef123', commit_message: 'x', actor: null, status: 'completed', conclusion: 'success',
        html_url: null, report_status: 'none', created_at: new Date().toISOString(), started_at: null, completed_at: null,
        duration_seconds: 250, options: {},
        stages: [{ id: 1, position: 0, key: 'deploy', name: 'Deployment', status: 'simulated', detail: null, log_excerpt: null,
          html_url: null, started_at: null, completed_at: null, duration_seconds: null }],
      },
    })
    renderPage(<OverviewPage />)
    expect(await screen.findByText('75%')).toBeInTheDocument()
    expect(screen.getByText('4m 10s')).toBeInTheDocument()
    expect(screen.getByText('3 GitHub · 1 local')).toBeInTheDocument()
    expect(await screen.findByText('Local run #7')).toBeInTheDocument()
    expect(screen.getByText('Simulated')).toBeInTheDocument()
    expect(screen.getByText(/38\/38 passed/)).toBeInTheDocument()
  })

  it('shows an error with retry when the backend is down', async () => {
    mockApi({ '/api/v1/overview': () => ({ status: 502, body: {} }) })
    renderPage(<OverviewPage />)
    expect(await screen.findByRole('alert')).toHaveTextContent('backend is not reachable')
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
  })
})
