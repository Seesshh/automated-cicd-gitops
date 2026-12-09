import type { ReactElement } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { render } from '@testing-library/react'
import { vi } from 'vitest'

type Handler = (url: URL, init?: RequestInit) => { status?: number; body: unknown }

/** Stub fetch with a route table: path -> handler. Unmatched paths return 404. */
export function mockApi(routes: Record<string, Handler | unknown>) {
  const calls: { url: URL; init?: RequestInit }[] = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://localhost')
    calls.push({ url, init })
    const route = routes[url.pathname]
    if (route === undefined) {
      return new Response(JSON.stringify({ detail: `no mock for ${url.pathname}` }), { status: 404 })
    }
    const result = typeof route === 'function' ? (route as Handler)(url, init) : { body: route }
    return new Response(JSON.stringify(result.body), {
      status: result.status ?? 200,
      headers: { 'Content-Type': 'application/json' },
    })
  })
  vi.stubGlobal('fetch', fetchMock)
  return { fetchMock, calls }
}

export function renderPage(ui: ReactElement, { path = '/', route = '/' }: { path?: string; route?: string } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[route]}>
        <Routes>
          <Route path={path} element={ui} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

export const emptyPage = { items: [], page: 1, per_page: 20, total: 0 }
