import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { StatusBadge } from './ui'
import { StageTimeline } from './StageTimeline'
import type { Stage } from '../api/types'

const stage = (over: Partial<Stage>): Stage => ({
  id: 1,
  position: 0,
  key: 'k',
  name: 'Stage',
  status: 'success',
  detail: null,
  log_excerpt: null,
  html_url: null,
  started_at: null,
  completed_at: null,
  duration_seconds: 3,
  ...over,
})

describe('StatusBadge', () => {
  it('labels statuses', () => {
    render(<StatusBadge status="in_progress" />)
    expect(screen.getByText('In progress')).toHaveAttribute('data-status', 'in_progress')
  })

  it('renders simulated distinctly from success', () => {
    render(
      <>
        <StatusBadge status="simulated" />
        <StatusBadge status="success" />
      </>,
    )
    expect(screen.getByText('Simulated').className).toContain('violet')
    expect(screen.getByText('Success').className).toContain('emerald')
  })
})

describe('StageTimeline', () => {
  it('opens the failed stage and shows its log', () => {
    render(
      <StageTimeline
        stages={[
          stage({ id: 1, name: 'Checkout' }),
          stage({ id: 2, name: 'Backend tests', status: 'failure', detail: 'pytest failed: 2/4 passed', log_excerpt: 'E assert 1 == 2' }),
        ]}
      />,
    )
    expect(screen.getByText('pytest failed: 2/4 passed')).toBeInTheDocument()
    expect(screen.getByText('E assert 1 == 2')).toBeInTheDocument()
  })
})
