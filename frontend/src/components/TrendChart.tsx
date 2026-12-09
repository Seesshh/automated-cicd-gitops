import type { TestTrend } from '../api/types'

/** Stacked bars of passed / failed / skipped tests per report, oldest left.
 * Plain SVG: the dashboard needs one small chart, not a charting library. */
export function TrendChart({ points }: { points: TestTrend[] }) {
  const width = 640
  const height = 160
  const pad = 24
  const max = Math.max(1, ...points.map((p) => p.total))
  const barW = Math.max(4, Math.min(28, (width - pad * 2) / Math.max(points.length, 1) - 4))
  const y = (v: number) => (v / max) * (height - pad * 2)

  return (
    <figure>
      <svg viewBox={`0 0 ${width} ${height}`} className="h-44 w-full" role="img" aria-label="Test results per run">
        <line x1={pad} x2={width - pad} y1={height - pad} y2={height - pad} stroke="#cbd5e1" />
        <text x={pad} y={14} fontSize="11" fill="#64748b">
          {max} tests
        </text>
        {points.map((p, i) => {
          const x = pad + i * (barW + 4)
          let top = height - pad
          const segments: [number, string, string][] = [
            [p.passed, '#10b981', 'passed'],
            [p.failed, '#f43f5e', 'failed'],
            [p.skipped, '#cbd5e1', 'skipped'],
          ]
          return (
            <g key={`${p.run_id}-${p.component}`}>
              <title>{`Run #${p.run_id} ${p.component}: ${p.passed} passed, ${p.failed} failed, ${p.skipped} skipped`}</title>
              {segments.map(([value, colour, name]) => {
                const h = y(value)
                top -= h
                return value > 0 ? <rect key={name} x={x} y={top} width={barW} height={h} fill={colour} rx={2} /> : null
              })}
            </g>
          )
        })}
      </svg>
      <figcaption className="mt-1 flex gap-4 text-xs text-slate-500">
        <span className="flex items-center gap-1">
          <span className="h-2 w-2 rounded-sm bg-emerald-500" /> passed
        </span>
        <span className="flex items-center gap-1">
          <span className="h-2 w-2 rounded-sm bg-rose-500" /> failed
        </span>
        <span className="flex items-center gap-1">
          <span className="h-2 w-2 rounded-sm bg-slate-300" /> skipped
        </span>
      </figcaption>
    </figure>
  )
}
