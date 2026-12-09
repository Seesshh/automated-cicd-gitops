import { Link } from 'react-router-dom'
import { useTestTrends } from '../api/queries'
import { PageHeader } from '../components/Layout'
import { TrendChart } from '../components/TrendChart'
import { Card, EmptyState, QueryView } from '../components/ui'
import { formatDuration, percent, timeAgo } from '../lib/format'

export function TestsPage() {
  const trends = useTestTrends()
  return (
    <>
      <PageHeader title="Test reports" subtitle="Parsed from the JUnit XML and coverage files each run produced." />
      <QueryView
        query={trends}
        isEmpty={(d) => d.length === 0}
        empty={<EmptyState title="No test reports yet">Run the local pipeline or let GitHub Actions upload its pipeline-report artefact.</EmptyState>}
      >
        {(points) => (
          <div className="space-y-6">
            <Card title="Results per report (oldest → newest)">
              <TrendChart points={points} />
            </Card>
            <Card title="Reports">
              <div className="overflow-x-auto">
                <table className="min-w-full text-sm">
                  <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
                    <tr>
                      <th className="py-2 pr-4">Run</th>
                      <th className="py-2 pr-4">Component</th>
                      <th className="py-2 pr-4">Passed</th>
                      <th className="py-2 pr-4">Failed</th>
                      <th className="py-2 pr-4">Skipped</th>
                      <th className="py-2 pr-4">Pass rate</th>
                      <th className="py-2 pr-4">Coverage</th>
                      <th className="py-2 pr-4">Time</th>
                      <th className="py-2">When</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {[...points].reverse().map((p) => (
                      <tr key={`${p.run_id}-${p.component}`}>
                        <td className="py-2 pr-4">
                          <Link className="text-sky-700 hover:underline" to={`/pipelines/${p.run_id}`}>
                            #{p.run_id}
                          </Link>
                        </td>
                        <td className="py-2 pr-4 capitalize">{p.component}</td>
                        <td className="py-2 pr-4 text-emerald-700">{p.passed}</td>
                        <td className={`py-2 pr-4 ${p.failed ? 'font-medium text-rose-700' : 'text-slate-500'}`}>{p.failed}</td>
                        <td className="py-2 pr-4 text-slate-500">{p.skipped}</td>
                        <td className="py-2 pr-4">{percent(p.pass_rate, 1)}</td>
                        <td className="py-2 pr-4">{percent(p.coverage_pct, 1)}</td>
                        <td className="py-2 pr-4">{formatDuration(p.duration_ms / 1000)}</td>
                        <td className="py-2 text-slate-500">{timeAgo(p.created_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          </div>
        )}
      </QueryView>
    </>
  )
}
