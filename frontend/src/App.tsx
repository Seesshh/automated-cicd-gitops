import { Link, Route, Routes } from 'react-router-dom'
import { Layout } from './components/Layout'
import { EmptyState } from './components/ui'
import { ClusterPage } from './pages/ClusterPage'
import { DeploymentDetailPage, DeploymentsPage } from './pages/DeploymentsPage'
import { ErrorsPage } from './pages/ErrorsPage'
import { ImagesPage } from './pages/ImagesPage'
import { OverviewPage } from './pages/OverviewPage'
import { PipelinesPage } from './pages/PipelinesPage'
import { RunDetailPage } from './pages/RunDetailPage'
import { SystemPage } from './pages/SystemPage'
import { TestsPage } from './pages/TestsPage'

export function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<OverviewPage />} />
        <Route path="pipelines" element={<PipelinesPage />} />
        <Route path="pipelines/:runId" element={<RunDetailPage />} />
        <Route path="tests" element={<TestsPage />} />
        <Route path="images" element={<ImagesPage />} />
        <Route path="deployments" element={<DeploymentsPage />} />
        <Route path="deployments/:deploymentId" element={<DeploymentDetailPage />} />
        <Route path="cluster" element={<ClusterPage />} />
        <Route path="errors" element={<ErrorsPage />} />
        <Route path="system" element={<SystemPage />} />
        <Route
          path="*"
          element={
            <EmptyState title="Page not found">
              <Link className="text-sky-700 underline" to="/">
                Back to the overview
              </Link>
            </EmptyState>
          }
        />
      </Route>
    </Routes>
  )
}
