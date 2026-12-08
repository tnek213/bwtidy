import { render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { AutoCommitContext, type AutoCommitState, type AutoCommitStatus, useAutoCommit } from '../commit/autoCommit.ts'
import type { QueueEntry } from '../api/queue.ts'
import { jsonResponse, mockFetch, newQueryClient } from '../test-utils.tsx'
import { QueryClientProvider } from '@tanstack/react-query'
import WriteAnnouncer, { announcement, SAVED_TEXT, SAVING_TEXT, type Watched, watchedAfter } from './WriteAnnouncer.tsx'

afterEach(() => {
  vi.unstubAllGlobals()
})

function watched(committing: boolean, commits: number | null, proposals: number | null = 0): Watched {
  return { committing, commits, proposals }
}

test('a write that starts or ends is said, and so are new proposals', () => {
  expect(announcement(watched(false, 0), watched(true, 0))).toBe(SAVING_TEXT)
  expect(announcement(watched(true, 0), watched(false, 1))).toBe(SAVED_TEXT)
  expect(announcement(watched(false, 0, 1), watched(false, 0, 2))).toBe('1 new MCP proposal to review.')
  expect(announcement(watched(true, 0, 0), watched(false, 1, 3))).toBe(`${SAVED_TEXT} 3 new MCP proposals to review.`)
})

test('a write that started and ended between two samples is said', () => {
  expect(announcement(watched(false, 4), watched(false, 5))).toBe(SAVED_TEXT)
})

test('nothing new is said: fewer proposals, the first list, no change, a write that failed', () => {
  expect(announcement(watched(false, 0, 2), watched(false, 0, 1))).toBeNull()
  expect(announcement(watched(false, 0, null), watched(false, 0, 4))).toBeNull()
  expect(announcement(watched(true, 0, 1), watched(true, 0, 1))).toBeNull()
  expect(announcement(watched(false, null), watched(false, 3))).toBeNull()
  expect(announcement(watched(true, 2), watched(false, 2))).toBeNull()
  expect(announcement(watched(false, 7), watched(false, 0))).toBeNull()
})

test('a count that rose while the next write runs is said once that write ends', () => {
  const running = watchedAfter(watched(true, 2), watched(true, 3))
  expect(running.commits).toBe(2)
  expect(announcement(running, watched(false, 3))).toBe(SAVED_TEXT)
  expect(watchedAfter(running, watched(false, 3)).commits).toBe(3)
  expect(watchedAfter(watched(true, 7), watched(true, 0)).commits).toBe(0)
})

function proposal(id: number): QueueEntry {
  return {
    id,
    createdAt: '2026-10-01T10:00:00Z',
    source: 'mcp',
    summary: `Rename ${id}`,
    status: 'pending',
    decidedAt: null,
    operation: {},
    diff: [],
    diffError: null,
    result: null,
  }
}

function Committing({ committing, commitCount }: { committing: boolean; commitCount: number }) {
  const outer = useAutoCommit()
  const status: AutoCommitStatus = {
    afterSeconds: 5,
    maxEntries: 50,
    pending: 0,
    committing,
    nextCommitAt: null,
    commitCount,
    phase: null,
  }
  const state: AutoCommitState = { ...outer, committing, status }
  return (
    <AutoCommitContext value={state}>
      <WriteAnnouncer />
    </AutoCommitContext>
  )
}

function renderAnnouncer(committing: boolean, commitCount: number) {
  mockFetch({ 'GET /api/queue?status=pending': () => jsonResponse(200, [proposal(1)]) })
  const queryClient = newQueryClient()
  const view = (now: boolean, count: number) => (
    <QueryClientProvider client={queryClient}>
      <Committing committing={now} commitCount={count} />
    </QueryClientProvider>
  )
  const { rerender } = render(view(committing, commitCount))
  return { region: screen.getByRole('status'), rerender: (now: boolean, count: number) => rerender(view(now, count)) }
}

test('the live region says the end of a write', async () => {
  const { region, rerender } = renderAnnouncer(true, 0)
  expect(region).toHaveTextContent('')
  rerender(false, 1)
  await waitFor(() => expect(region).toHaveTextContent(SAVED_TEXT))
})

test('the live region says a write that started and ended between two status samples', async () => {
  const { region, rerender } = renderAnnouncer(false, 4)
  expect(region).toHaveTextContent('')
  rerender(false, 5)
  await waitFor(() => expect(region).toHaveTextContent(SAVED_TEXT))
})

test('the live region says the end of a write once, also when the status comes after the local end', async () => {
  const { region, rerender } = renderAnnouncer(false, 0)
  rerender(true, 0)
  await waitFor(() => expect(region.textContent?.trim()).toBe(SAVING_TEXT))
  // A no-break space follows every other announcement, so the raw text shows one said again.
  const saving = region.textContent
  // The local commit ended before the status with the new count came.
  rerender(false, 0)
  expect(region.textContent).toBe(saving)
  rerender(false, 1)
  await waitFor(() => expect(region.textContent?.trim()).toBe(SAVED_TEXT))
  const saved = region.textContent
  rerender(false, 1)
  expect(region.textContent).toBe(saved)
})
