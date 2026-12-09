// Types mirroring backend/app/schemas.py. Keep the two in step.

export type RunStatus = 'queued' | 'in_progress' | 'completed'
export type StageStatus = 'pending' | 'in_progress' | 'success' | 'failure' | 'skipped' | 'cancelled' | 'simulated'
export type DeploymentStatus =
  | 'pending'
  | 'syncing'
  | 'progressing'
  | 'healthy'
  | 'degraded'
  | 'failed'
  | 'superseded'
  | 'simulated'

export interface Page<T> {
  items: T[]
  page: number
  per_page: number
  total: number
}

export interface Stage {
  id: number
  position: number
  key: string
  name: string
  status: StageStatus
  detail: string | null
  log_excerpt: string | null
  html_url: string | null
  started_at: string | null
  completed_at: string | null
  duration_seconds: number | null
}

export interface RunSummary {
  id: number
  source: 'local' | 'github'
  external_id: string | null
  run_number: number | null
  run_attempt: number
  workflow_name: string
  event: string
  branch: string | null
  commit_sha: string | null
  commit_message: string | null
  actor: string | null
  status: RunStatus
  conclusion: string | null
  html_url: string | null
  report_status: string
  created_at: string
  started_at: string | null
  completed_at: string | null
  duration_seconds: number | null
}

export interface RunDetail extends RunSummary {
  options: Record<string, unknown>
  stages: Stage[]
}

export interface TestCase {
  id: number
  suite: string
  name: string
  status: 'passed' | 'failed' | 'skipped' | 'error'
  duration_ms: number
  message: string | null
}

export interface TestReport {
  id: number
  run_id: number
  component: string
  framework: string
  total: number
  passed: number
  failed: number
  skipped: number
  errors: number
  duration_ms: number
  coverage_pct: number | null
  created_at: string
  cases: TestCase[]
}

export interface QualityIssue {
  file: string
  line: number | null
  rule: string | null
  message: string
  severity: 'error' | 'warning'
}

export interface QualityReport {
  id: number
  run_id: number
  component: string
  tool: string
  error_count: number
  warning_count: number
  issues: QualityIssue[]
  created_at: string
}

export interface Image {
  id: number
  run_id: number | null
  component: string
  repository: string
  tag: string
  digest: string | null
  size_bytes: number | null
  platforms: string[]
  pushed: boolean
  builder: 'local' | 'ci'
  vulnerabilities: Record<string, number>
  created_at: string
}

export interface DeploymentEvent {
  id: number
  source: string
  type: string
  message: string
  occurred_at: string
}

export interface Deployment {
  id: number
  run_id: number | null
  environment: string
  target: 'simulated' | 'kubernetes'
  status: DeploymentStatus
  images: Record<string, string>
  gitops_revision: string | null
  message: string | null
  created_at: string
  updated_at: string
  finished_at: string | null
}

export interface DeploymentDetail extends Deployment {
  events: DeploymentEvent[]
}

export interface ErrorEvent {
  id: number
  source: string
  severity: 'error' | 'warning'
  title: string
  message: string
  context: Record<string, unknown>
  run_id: number | null
  occurrences: number
  status: 'open' | 'resolved'
  first_seen: string
  last_seen: string
}

export interface Workload {
  kind: string
  name: string
  desired: number
  ready: number
  updated: number
  available: number
  images: string[]
  progress_reason: string | null
  generation_observed: boolean
}

export interface Pod {
  name: string
  phase: string
  ready: boolean
  restarts: number
  image_ids: string[]
  waiting_reason: string | null
  node: string | null
  started_at: string | null
}

export interface Hpa {
  name: string
  target: string
  min: number | null
  max: number | null
  current: number | null
  desired: number | null
  cpu_utilisation: number | null
}

export interface KubeEvent {
  reason: string
  message: string
  object: string
  count: number
  last_seen: string | null
}

export interface KubernetesData {
  namespace_exists?: boolean
  workloads?: Workload[]
  pods?: Pod[]
  hpas?: Hpa[]
  events?: KubeEvent[]
}

export interface ArgoData {
  name?: string
  repo_url?: string
  path?: string
  target_revision?: string
  sync_status?: string
  revision?: string | null
  health_status?: string
  operation_phase?: string | null
  operation_message?: string | null
  reconciled_at?: string | null
  auto_sync?: boolean
  conditions?: { type: string; message: string }[]
  resources?: { kind: string; name: string; status: string | null; health: string | null }[]
  history?: { id: number; revision: string; deployed_at: string }[]
}

export interface Snapshot<T> {
  kind: string
  available: boolean
  data: T
  error: string | null
  observed_at: string
}

export interface Cluster {
  kubernetes: Snapshot<KubernetesData> | null
  argocd: Snapshot<ArgoData> | null
  namespace: string
  argocd_app: string
}

export interface Overview {
  window_days: number
  runs: {
    total: number
    local: number
    github: number
    in_progress: number
    success_rate: number | null
    median_duration_seconds: number | null
  }
  latest_run_id: number | null
  latest_tests: { component: string; total: number; passed: number; failed: number; coverage_pct: number | null; run_id: number }[]
  latest_deployment_id: number | null
  latest_simulated_deployment_id: number | null
  delivery: {
    deployments: number
    deployments_per_week: number | null
    median_lead_time_minutes: number | null
    change_failure_rate: number | null
  }
  cluster: {
    kubernetes_available: boolean
    argocd_available: boolean
    sync_status: string | null
    health_status: string | null
    observed_at: string | null
  }
  open_errors: number
}

export interface TestTrend {
  run_id: number
  component: string
  created_at: string
  total: number
  passed: number
  failed: number
  skipped: number
  duration_ms: number
  coverage_pct: number | null
  pass_rate: number | null
}

export interface Collector {
  name: string
  last_success_at: string | null
  last_error_at: string | null
  last_error: string | null
  details: Record<string, unknown>
}

export interface SystemStatus {
  version: string
  git_sha: string
  environment: string
  database: string
  background_jobs: boolean
  admin_token_required: boolean
  local_pipeline: { enabled: boolean; docker_cli_found: boolean; node_found: boolean; frontend_dependencies_installed: boolean }
  github: {
    repository: string | null
    workflow_file: string
    token_configured: boolean
    webhook_secret_configured: boolean
    polling: boolean
  }
  kubernetes: { mode: string; namespace: string; argocd_namespace: string; argocd_app: string; argocd_webhook_configured: boolean }
  collectors: Collector[]
}

export interface Accepted {
  status: 'accepted'
  detail: string
  run_id: number | null
}
