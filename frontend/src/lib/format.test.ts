import { describe, expect, it } from 'vitest'
import { formatBytes, formatDuration, percent, runState, shortSha, timeAgo } from './format'

describe('format helpers', () => {
  it('formats durations', () => {
    expect(formatDuration(null)).toBe('—')
    expect(formatDuration(42)).toBe('42s')
    expect(formatDuration(125)).toBe('2m 5s')
    expect(formatDuration(3720)).toBe('1h 2m')
  })

  it('formats bytes', () => {
    expect(formatBytes(null)).toBe('—')
    expect(formatBytes(512)).toBe('512 B')
    expect(formatBytes(61_234_567)).toBe('58 MB')
  })

  it('formats relative time', () => {
    const now = new Date('2026-11-06T12:00:00Z')
    expect(timeAgo('2026-11-06T11:59:55Z', now)).toBe('just now')
    expect(timeAgo('2026-11-06T11:55:00Z', now)).toBe('5m ago')
    expect(timeAgo('2026-11-04T12:00:00Z', now)).toBe('2d ago')
    expect(timeAgo(null, now)).toBe('—')
  })

  it('derives a run state and short values', () => {
    expect(runState({ status: 'in_progress', conclusion: null })).toBe('in_progress')
    expect(runState({ status: 'completed', conclusion: 'failure' })).toBe('failure')
    expect(shortSha('0123456789')).toBe('0123456')
    expect(percent(null)).toBe('—')
    expect(percent(83.25, 1)).toBe('83.3%')
  })
})
