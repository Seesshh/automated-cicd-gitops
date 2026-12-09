import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useImages } from '../api/queries'
import { PageHeader } from '../components/Layout'
import { Card, EmptyState, Mono, Pagination, QueryView, Select, StatusBadge } from '../components/ui'
import { formatBytes, timeAgo } from '../lib/format'

export function ImagesPage() {
  const [component, setComponent] = useState('')
  const [builder, setBuilder] = useState('')
  const [page, setPage] = useState(1)
  const images = useImages({ component: component || undefined, builder: builder || undefined, page })

  return (
    <>
      <PageHeader title="Docker images" subtitle="Images built by CI (published to a registry) and by local runs (kept on this machine)." />
      <Card
        actions={
          <div className="flex flex-wrap gap-3">
            <Select label="Component" value={component} onChange={(v) => { setComponent(v); setPage(1) }} options={[['', 'All'], ['backend', 'Backend'], ['frontend', 'Frontend']]} />
            <Select label="Built by" value={builder} onChange={(v) => { setBuilder(v); setPage(1) }} options={[['', 'Anyone'], ['ci', 'CI'], ['local', 'Local run']]} />
          </div>
        }
        title="Images"
      >
        <QueryView query={images} isEmpty={(d) => d.total === 0} empty={<EmptyState title="No images recorded">A local run with Docker available, or a CI run, will add images here.</EmptyState>}>
          {(data) => (
            <>
              <div className="overflow-x-auto">
                <table className="min-w-full text-sm">
                  <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
                    <tr>
                      <th className="py-2 pr-4">Image</th>
                      <th className="py-2 pr-4">Digest / ID</th>
                      <th className="py-2 pr-4">Size</th>
                      <th className="py-2 pr-4">Platforms</th>
                      <th className="py-2 pr-4">Registry</th>
                      <th className="py-2 pr-4">Vulnerabilities</th>
                      <th className="py-2">Built</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {data.items.map((i) => (
                      <tr key={i.id}>
                        <td className="py-2 pr-4">
                          <Mono>
                            {i.repository}:{i.tag}
                          </Mono>
                          {i.run_id && (
                            <Link to={`/pipelines/${i.run_id}`} className="ml-2 text-xs text-sky-700 hover:underline">
                              run #{i.run_id}
                            </Link>
                          )}
                        </td>
                        <td className="py-2 pr-4 font-mono text-xs text-slate-600" title={i.digest ?? ''}>
                          {i.digest ? `${i.digest.slice(0, 19)}…` : '—'}
                        </td>
                        <td className="py-2 pr-4">{formatBytes(i.size_bytes)}</td>
                        <td className="py-2 pr-4 text-slate-600">{i.platforms.join(', ') || '—'}</td>
                        <td className="py-2 pr-4">{i.pushed ? <StatusBadge status="success" className="!font-normal" /> : <span className="text-slate-500">local only</span>}</td>
                        <td className="py-2 pr-4 text-slate-600">
                          {Object.keys(i.vulnerabilities).length
                            ? Object.entries(i.vulnerabilities).map(([k, v]) => `${v} ${k}`).join(', ')
                            : '—'}
                        </td>
                        <td className="py-2 text-slate-500">
                          {i.builder === 'ci' ? 'CI' : 'Local'} · {timeAgo(i.created_at)}
                        </td>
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
    </>
  )
}
