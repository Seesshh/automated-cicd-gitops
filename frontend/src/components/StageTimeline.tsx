import { useState } from 'react'
import type { Stage } from '../api/types'
import { formatDuration } from '../lib/format'
import { LogBlock, StatusBadge } from './ui'

const DOT: Record<string, string> = {
  success: 'bg-emerald-500',
  failure: 'bg-rose-500',
  in_progress: 'bg-sky-500 animate-pulse',
  pending: 'bg-slate-300',
  skipped: 'bg-slate-200 ring-1 ring-slate-300',
  cancelled: 'bg-amber-400',
  simulated: 'bg-violet-500',
}

/** Ordered stages of one run, each expandable to its detail and log excerpt. */
export function StageTimeline({ stages }: { stages: Stage[] }) {
  const [open, setOpen] = useState<number | null>(() => stages.find((s) => s.status === 'failure')?.id ?? null)
  return (
    <ol className="space-y-2">
      {stages.map((stage) => {
        const expanded = open === stage.id
        const hasMore = Boolean(stage.detail || stage.log_excerpt)
        return (
          <li key={stage.id} className="rounded-lg border border-slate-200">
            <button
              type="button"
              className="flex w-full items-center gap-3 px-3 py-2 text-left disabled:cursor-default"
              onClick={() => setOpen(expanded ? null : stage.id)}
              disabled={!hasMore}
              aria-expanded={expanded}
            >
              <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${DOT[stage.status] ?? 'bg-slate-300'}`} aria-hidden />
              <span className="flex-1 text-sm font-medium text-slate-800">{stage.name}</span>
              <span className="hidden text-xs text-slate-500 sm:inline">{formatDuration(stage.duration_seconds)}</span>
              <StatusBadge status={stage.status} />
            </button>
            {expanded && (
              <div className="space-y-2 border-t border-slate-100 px-3 py-2">
                {stage.detail && <p className="text-sm text-slate-700">{stage.detail}</p>}
                {stage.html_url && (
                  <a className="text-sm text-sky-700 underline" href={stage.html_url} target="_blank" rel="noreferrer">
                    Open job on GitHub
                  </a>
                )}
                {stage.log_excerpt && <LogBlock text={stage.log_excerpt} />}
              </div>
            )}
          </li>
        )
      })}
    </ol>
  )
}
