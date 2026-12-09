import { describe, expect, it, vi } from 'vitest'
import { act, renderHook } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { applyEvent, useEventStream } from './useEventStream'

class FakeEventSource {
  static last: FakeEventSource
  listeners: Record<string, (() => void)[]> = {}
  onerror: (() => void) | null = null
  closed = false
  constructor(public url: string) {
    FakeEventSource.last = this
  }
  addEventListener(type: string, fn: () => void) {
    ;(this.listeners[type] ??= []).push(fn)
  }
  emit(type: string) {
    for (const fn of this.listeners[type] ?? []) fn()
  }
  close() {
    this.closed = true
  }
}

describe('useEventStream', () => {
  it('maps backend events to query invalidations', () => {
    const qc = new QueryClient()
    const spy = vi.spyOn(qc, 'invalidateQueries')
    applyEvent(qc, 'deployment.updated')
    expect(spy.mock.calls.map((c) => c[0]?.queryKey)).toEqual([['deployments'], ['deployment'], ['overview']])
    applyEvent(qc, 'unknown.event')
    expect(spy).toHaveBeenCalledTimes(3)
  })

  it('goes live on the ready event and falls back to polling after errors', () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    const qc = new QueryClient()
    const spy = vi.spyOn(qc, 'invalidateQueries')
    const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    const { result, unmount } = renderHook(() => useEventStream(), { wrapper })
    expect(result.current).toBe('connecting')
    expect(FakeEventSource.last.url).toBe('/api/v1/events/stream')

    act(() => FakeEventSource.last.emit('ready'))
    expect(result.current).toBe('live')
    act(() => FakeEventSource.last.emit('run.updated'))
    expect(spy).toHaveBeenCalledWith({ queryKey: ['runs'] })

    act(() => {
      for (let i = 0; i < 3; i += 1) FakeEventSource.last.onerror?.()
    })
    expect(result.current).toBe('polling')
    expect(FakeEventSource.last.closed).toBe(true)
    unmount()
  })
})
