import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiGet, apiSend } from './client'
import type {
  Accepted,
  Cluster,
  Deployment,
  DeploymentDetail,
  ErrorEvent,
  Image,
  Overview,
  Page,
  QualityReport,
  RunDetail,
  RunSummary,
  SystemStatus,
  TestReport,
  TestTrend,
} from './types'

// Query keys are grouped by the SSE event that invalidates them
// (see hooks/useEventStream.ts).
export const keys = {
  overview: ['overview'] as const,
  runs: (filters: Record<string, unknown>) => ['runs', filters] as const,
  run: (id: number) => ['run', id] as const,
  runTests: (id: number) => ['run', id, 'tests'] as const,
  runQuality: (id: number) => ['run', id, 'quality'] as const,
  runImages: (id: number) => ['run', id, 'images'] as const,
  trends: ['tests', 'trends'] as const,
  images: (filters: Record<string, unknown>) => ['images', filters] as const,
  deployments: (filters: Record<string, unknown>) => ['deployments', filters] as const,
  deployment: (id: number) => ['deployment', id] as const,
  cluster: ['cluster'] as const,
  errors: (filters: Record<string, unknown>) => ['errors', filters] as const,
  system: ['system'] as const,
}

// While a run is active, poll it even if the event stream is down.
const activeRunInterval = (run: RunDetail | undefined) => (run && run.status !== 'completed' ? 3000 : false)

export const useOverview = () => useQuery({ queryKey: keys.overview, queryFn: () => apiGet<Overview>('/api/v1/overview') })

export interface RunFilters {
  source?: string
  status?: string
  conclusion?: string
  page?: number
}

export const useRuns = (filters: RunFilters) =>
  useQuery({
    queryKey: keys.runs({ ...filters }),
    queryFn: () => apiGet<Page<RunSummary>>('/api/v1/runs', { per_page: 20, ...filters }),
    placeholderData: (prev) => prev,
  })

export const useRun = (id: number) =>
  useQuery({
    queryKey: keys.run(id),
    queryFn: () => apiGet<RunDetail>(`/api/v1/runs/${id}`),
    refetchInterval: (q) => activeRunInterval(q.state.data),
  })

export const useRunTests = (id: number) =>
  useQuery({ queryKey: keys.runTests(id), queryFn: () => apiGet<TestReport[]>(`/api/v1/runs/${id}/tests`) })

export const useRunQuality = (id: number) =>
  useQuery({ queryKey: keys.runQuality(id), queryFn: () => apiGet<QualityReport[]>(`/api/v1/runs/${id}/quality`) })

export const useRunImages = (id: number) =>
  useQuery({ queryKey: keys.runImages(id), queryFn: () => apiGet<Image[]>(`/api/v1/runs/${id}/images`) })

export const useTestTrends = () =>
  useQuery({ queryKey: keys.trends, queryFn: () => apiGet<TestTrend[]>('/api/v1/tests/trends', { limit: 30 }) })

export const useImages = (filters: { component?: string; builder?: string; page?: number }) =>
  useQuery({
    queryKey: keys.images({ ...filters }),
    queryFn: () => apiGet<Page<Image>>('/api/v1/images', { per_page: 25, ...filters }),
    placeholderData: (prev) => prev,
  })

export const useDeployments = (filters: { target?: string; page?: number }) =>
  useQuery({
    queryKey: keys.deployments({ ...filters }),
    queryFn: () => apiGet<Page<Deployment>>('/api/v1/deployments', { per_page: 25, ...filters }),
    placeholderData: (prev) => prev,
  })

export const useDeployment = (id: number) =>
  useQuery({ queryKey: keys.deployment(id), queryFn: () => apiGet<DeploymentDetail>(`/api/v1/deployments/${id}`) })

export const useCluster = () => useQuery({ queryKey: keys.cluster, queryFn: () => apiGet<Cluster>('/api/v1/cluster') })

export const useErrors = (filters: { source?: string; status?: string; page?: number }) =>
  useQuery({
    queryKey: keys.errors({ ...filters }),
    queryFn: () => apiGet<Page<ErrorEvent>>('/api/v1/errors', { per_page: 25, ...filters }),
    placeholderData: (prev) => prev,
  })

export const useSystemStatus = () =>
  useQuery({ queryKey: keys.system, queryFn: () => apiGet<SystemStatus>('/api/v1/system/status') })

export function useTriggerLocalPipeline() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: { include_docker: boolean; include_frontend: boolean }) =>
      apiSend<Accepted>('POST', '/api/v1/pipelines/local', body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['runs'] }),
  })
}

export function useGitHubSync() {
  return useMutation({ mutationFn: () => apiSend<Accepted>('POST', '/api/v1/github/sync') })
}

export function useRefreshCluster() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => apiSend<Cluster>('POST', '/api/v1/cluster/refresh'),
    onSuccess: (data) => qc.setQueryData(keys.cluster, data),
  })
}

export function useUpdateError() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, status }: { id: number; status: 'open' | 'resolved' }) =>
      apiSend<ErrorEvent>('PATCH', `/api/v1/errors/${id}`, { status }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['errors'] })
      qc.invalidateQueries({ queryKey: keys.overview })
    },
  })
}
