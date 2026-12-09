import { describe, expect, it } from 'vitest'
import { screen } from '@testing-library/react'
import { ClusterPage } from './ClusterPage'
import { DeploymentsPage } from './DeploymentsPage'
import { mockApi, renderPage } from '../test/utils'

describe('ClusterPage', () => {
  it('explains why the cluster is not connected', async () => {
    mockApi({
      '/api/v1/cluster': {
        kubernetes: { kind: 'kubernetes', available: false, data: {}, error: 'No Kubernetes configuration found', observed_at: new Date().toISOString() },
        argocd: null,
        namespace: 'pipeline-dashboard',
        argocd_app: 'pipeline-dashboard',
      },
    })
    renderPage(<ClusterPage />)
    expect(await screen.findByText('Kubernetes not connected')).toBeInTheDocument()
    expect(screen.getByText('No Kubernetes configuration found')).toBeInTheDocument()
    expect(screen.getByText('Argo CD not connected')).toBeInTheDocument()
  })

  it('shows workloads and Argo CD status when connected', async () => {
    const now = new Date().toISOString()
    mockApi({
      '/api/v1/cluster': {
        kubernetes: {
          kind: 'kubernetes', available: true, error: null, observed_at: now,
          data: {
            namespace_exists: true,
            workloads: [{ kind: 'Deployment', name: 'backend-api', desired: 2, ready: 2, updated: 2, available: 2, images: ['ghcr.io/x/backend@sha256:1'], progress_reason: 'NewReplicaSetAvailable', generation_observed: true }],
            pods: [{ name: 'backend-api-1', phase: 'Running', ready: true, restarts: 0, image_ids: [], waiting_reason: null, node: 'minikube', started_at: now }],
            hpas: [], events: [],
          },
        },
        argocd: {
          kind: 'argocd', available: true, error: null, observed_at: now,
          data: { sync_status: 'Synced', health_status: 'Healthy', revision: 'abc1234', repo_url: 'https://github.com/x/y', path: 'deploy', target_revision: 'main', auto_sync: true, resources: [], history: [], conditions: [] },
        },
        namespace: 'pipeline-dashboard',
        argocd_app: 'pipeline-dashboard',
      },
    })
    renderPage(<ClusterPage />)
    expect(await screen.findByText('backend-api')).toBeInTheDocument()
    expect(screen.getByText('2/2')).toBeInTheDocument()
    expect(screen.getByText('Synced')).toBeInTheDocument()
    expect(screen.getByText('On (prune + self-heal)')).toBeInTheDocument()
  })
})

describe('DeploymentsPage', () => {
  it('labels simulated deployments so they cannot pass for real ones', async () => {
    const now = new Date().toISOString()
    mockApi({
      '/api/v1/deployments': {
        items: [
          { id: 2, run_id: 5, environment: 'local-simulation', target: 'simulated', status: 'simulated', images: {}, gitops_revision: null, message: 'Simulated deployment. No Kubernetes cluster is configured; nothing was deployed anywhere.', created_at: now, updated_at: now, finished_at: now },
          { id: 1, run_id: 4, environment: 'minikube', target: 'kubernetes', status: 'healthy', images: {}, gitops_revision: 'feedc0ffee', message: null, created_at: now, updated_at: now, finished_at: now },
        ],
        page: 1, per_page: 25, total: 2,
      },
    })
    renderPage(<DeploymentsPage />)
    expect(await screen.findByText('Simulated · no cluster')).toBeInTheDocument()
    expect(screen.getByText('Kubernetes', { selector: 'span' })).toBeInTheDocument()
    expect(screen.getByText(/nothing was deployed anywhere/)).toBeInTheDocument()
  })
})
