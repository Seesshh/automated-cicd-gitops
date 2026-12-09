import { useEffect, useState } from 'react'
import { useQueryClient, type QueryClient } from '@tanstack/react-query'
import { apiUrl } from '../api/client'

export type StreamState = 'connecting' | 'live' | 'polling'

// Which cached queries each backend event makes stale.
export const EVENT_INVALIDATIONS: Record<string, readonly (readonly unknown[])[]> = {
  'run.updated': [['runs'], ['run'], ['overview']],
  'report.ingested': [['run'], ['tests'], ['overview']],
  'image.published': [['images'], ['run']],
  'deployment.updated': [['deployments'], ['deployment'], ['overview']],
  'cluster.updated': [['cluster'], ['overview']],
  'error.created': [['errors'], ['overview']],
  'system.updated': [['system']],
}

export function applyEvent(qc: QueryClient, eventType: string): void {
  for (const queryKey of EVENT_INVALIDATIONS[eventType] ?? []) {
    qc.invalidateQueries({ queryKey: [...queryKey] })
  }
}

const POLL_MS = 15000
const MAX_FAILURES = 3

/** Subscribe to the backend's SSE stream and refresh affected queries.
 * After repeated failures, fall back to polling every 15 s. */
export function useEventStream(): StreamState {
  const qc = useQueryClient()
  const [state, setState] = useState<StreamState>(() => (typeof EventSource === 'undefined' ? 'polling' : 'connecting'))

  useEffect(() => {
    if (typeof EventSource === 'undefined') {
      const timer = window.setInterval(() => qc.invalidateQueries(), POLL_MS)
      return () => window.clearInterval(timer)
    }
    let failures = 0
    let source: EventSource | null = null
    let pollTimer: number | undefined
    let retryTimer: number | undefined

    const connect = () => {
      source = new EventSource(apiUrl('/api/v1/events/stream'))
      source.addEventListener('ready', () => {
        failures = 0
        setState('live')
        window.clearInterval(pollTimer)
        pollTimer = undefined
      })
      for (const type of Object.keys(EVENT_INVALIDATIONS)) {
        source.addEventListener(type, () => applyEvent(qc, type))
      }
      source.onerror = () => {
        failures += 1
        if (failures >= MAX_FAILURES) {
          source?.close()
          setState('polling')
          if (pollTimer === undefined) pollTimer = window.setInterval(() => qc.invalidateQueries(), POLL_MS)
          // Keep trying to get back to live updates in the background.
          retryTimer = window.setTimeout(() => {
            failures = 0
            connect()
          }, 30000)
        }
      }
    }
    connect()
    return () => {
      source?.close()
      window.clearInterval(pollTimer)
      window.clearTimeout(retryTimer)
    }
  }, [qc])

  return state
}
