import { useState, type ReactNode } from 'react'
import { NavLink, Outlet } from 'react-router-dom'
import { getAdminToken, setAdminToken } from '../api/client'
import { useEventStream, type StreamState } from '../hooks/useEventStream'

const NAV: [string, string][] = [
  ['/', 'Overview'],
  ['/pipelines', 'Pipelines'],
  ['/tests', 'Test reports'],
  ['/images', 'Images'],
  ['/deployments', 'Deployments'],
  ['/cluster', 'Kubernetes & Argo CD'],
  ['/errors', 'Logs & errors'],
  ['/system', 'System'],
]

function StreamIndicator({ state }: { state: StreamState }) {
  const map = {
    live: ['bg-emerald-400', 'Live updates'],
    connecting: ['bg-amber-400', 'Connecting…'],
    polling: ['bg-slate-400', 'Polling every 15 s'],
  } as const
  const [dot, label] = map[state]
  return (
    <span className="flex items-center gap-2 text-xs text-slate-300" title="Server-Sent Events from the backend">
      <span className={`h-2 w-2 rounded-full ${dot}`} aria-hidden />
      {label}
    </span>
  )
}

function AdminToken() {
  const [token, setToken] = useState(getAdminToken())
  const [editing, setEditing] = useState(false)
  if (!editing) {
    return (
      <button type="button" className="text-xs text-slate-400 underline hover:text-slate-200" onClick={() => setEditing(true)}>
        {token ? 'Admin token set' : 'Set admin token'}
      </button>
    )
  }
  return (
    <form
      className="flex gap-1"
      onSubmit={(e) => {
        e.preventDefault()
        setAdminToken(token.trim())
        setEditing(false)
      }}
    >
      <input
        type="password"
        aria-label="Admin token"
        className="w-32 rounded bg-slate-800 px-2 py-1 text-xs text-slate-100"
        value={token}
        onChange={(e) => setToken(e.target.value)}
        placeholder="only if ADMIN_TOKEN is set"
      />
      <button type="submit" className="rounded bg-slate-700 px-2 text-xs text-slate-100">
        Save
      </button>
    </form>
  )
}

export function Layout() {
  const stream = useEventStream()
  const [menuOpen, setMenuOpen] = useState(false)
  return (
    <div className="min-h-screen lg:flex">
      <aside className="bg-slate-900 text-slate-100 lg:sticky lg:top-0 lg:flex lg:h-screen lg:w-60 lg:flex-col">
        <div className="flex items-center justify-between px-4 py-4">
          <div>
            <p className="text-sm font-semibold tracking-tight">Pipeline Dashboard</p>
            <p className="text-xs text-slate-400">CI/CD · GitOps · Kubernetes</p>
          </div>
          <button
            type="button"
            className="rounded px-2 py-1 text-sm text-slate-300 lg:hidden"
            onClick={() => setMenuOpen((v) => !v)}
            aria-expanded={menuOpen}
            aria-controls="main-nav"
          >
            Menu
          </button>
        </div>
        <nav id="main-nav" className={`${menuOpen ? 'block' : 'hidden'} px-2 pb-3 lg:block lg:flex-1`}>
          {NAV.map(([to, label]) => (
            <NavLink
              key={to}
              to={to}
              end={to === '/'}
              onClick={() => setMenuOpen(false)}
              className={({ isActive }) =>
                `block rounded-md px-3 py-2 text-sm ${isActive ? 'bg-slate-800 font-medium text-white' : 'text-slate-300 hover:bg-slate-800/60'}`
              }
            >
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="hidden space-y-2 border-t border-slate-800 px-4 py-3 lg:block">
          <StreamIndicator state={stream} />
          <AdminToken />
        </div>
      </aside>
      <main className="flex-1 px-4 py-6 sm:px-6 lg:px-8">
        <div className="mb-4 flex items-center justify-between lg:hidden">
          <span className="rounded bg-slate-900 px-2 py-1">
            <StreamIndicator state={stream} />
          </span>
        </div>
        <div className="mx-auto max-w-7xl">
          <Outlet />
        </div>
      </main>
    </div>
  )
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: string; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-slate-500">{subtitle}</p>}
      </div>
      {actions}
    </div>
  )
}
