import { Box } from '@mui/material'
import { useEffect, useRef, useState } from 'react'
import { isUiEntry, useAutoCommit } from '../commit/autoCommit.ts'
import { useQueue } from '../api/queue.ts'
import { VISUALLY_HIDDEN } from '../shared/visuallyHidden.ts'

export interface Watched {
  committing: boolean
  // The status's commitCount, null until the first status. In the watched state it is the
  // count whose writes were said, so a write that ended between two samples is still said.
  commits: number | null
  // Null until the pending list first came, so the proposals already there are not news.
  proposals: number | null
}

export const SAVING_TEXT = 'Saving the changes.'
export const SAVED_TEXT = 'The write is done.'

function ended(before: Watched, now: Watched): boolean {
  return !now.committing && before.commits !== null && now.commits !== null && now.commits > before.commits
}

// What changed without a click and only shows, said in words: a write that starts or ends
// (a failure has its own alert) and new MCP proposals. The end comes from the commitCount, as a
// short write may start and end between two samples of committing.
export function announcement(before: Watched, now: Watched): string | null {
  const lines: string[] = []
  if (ended(before, now)) {
    lines.push(SAVED_TEXT)
  } else if (!before.committing && now.committing) {
    lines.push(SAVING_TEXT)
  }
  const added = before.proposals !== null && now.proposals !== null ? now.proposals - before.proposals : 0
  if (added > 0) {
    lines.push(added === 1 ? '1 new MCP proposal to review.' : `${added} new MCP proposals to review.`)
  }
  return lines.length > 0 ? lines.join(' ') : null
}

// The watched state after a sample. A count that rose while a write still runs is said when it
// ends, and a count that fell (the worker started again) is taken as it is.
export function watchedAfter(before: Watched, now: Watched): Watched {
  const waits = now.committing && before.commits !== null && now.commits !== null && now.commits >= before.commits
  return { ...now, commits: waits ? before.commits : now.commits }
}

// A polite live region on every page of the app.
export default function WriteAnnouncer() {
  const { committing, status } = useAutoCommit()
  const commits = status?.commitCount ?? null
  const pending = useQueue('pending').data
  const proposals = pending ? pending.filter((entry) => !isUiEntry(entry)).length : null
  const watched = useRef<Watched>({ committing, commits, proposals })
  const [said, setSaid] = useState({ text: '', count: 0 })

  useEffect(() => {
    const now = { committing, commits, proposals }
    const text = announcement(watched.current, now)
    watched.current = watchedAfter(watched.current, now)
    if (text !== null) {
      setSaid((old) => ({ text, count: old.count + 1 }))
    }
  }, [committing, commits, proposals])

  return (
    <Box role="status" data-testid="announcer" sx={VISUALLY_HIDDEN}>
      {/* A no-break space every other time, so the same words are read out again. */}
      {said.text}
      {said.count % 2 === 1 ? ' ' : ''}
    </Box>
  )
}
