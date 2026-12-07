import { Alert, Button, DialogContentText } from '@mui/material'
import { useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { reencryptOldBackups } from '../api/changeLog.ts'
import { type QueueEntry, queueQueryKey } from '../api/queue.ts'
import { EarlierPasswordField } from '../shared/EarlierPasswordField.tsx'
import { FormDialog } from '../shared/FormDialog.tsx'
import { refusalOf } from '../shared/generatorRules.ts'
import { reencryptedText } from '../shared/earlierPassword.ts'

const OPENED =
  'The secret values queued before the change can be written now. Approve the pending ones or let the ' +
  'auto-commit write them, and retry the failed ones.'

// Asks for an earlier master password and answers what it opened, or stays open with the refusal.
function EarlierPasswordForm({ onClose, onOpened }: { onClose: () => void; onOpened: (text: string) => void }) {
  const queryClient = useQueryClient()
  const [password, setPassword] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const closed = useRef(false)

  async function open() {
    setSending(true)
    setError(null)
    try {
      const answer = await reencryptOldBackups(queryClient, password)
      await queryClient.invalidateQueries({ queryKey: queueQueryKey })
      if (!closed.current) {
        onOpened(answer.reencrypted > 0 ? `${OPENED} ${reencryptedText(answer)}` : OPENED)
      }
      return
    } catch (caught) {
      setError(refusalOf(caught))
    }
    setSending(false)
  }

  return (
    <FormDialog
      title="Earlier master password"
      submitLabel="Open"
      canSubmit={password !== '' && !sending}
      onClose={() => {
        closed.current = true
        onClose()
      }}
      onSubmit={() => void open()}
    >
      <DialogContentText>
        Type the master password you had when these secret values were queued. bwtidy also re-encrypts the old
        backups it opens with your current master password.
      </DialogContentText>
      <EarlierPasswordField
        label="Earlier master password"
        value={password}
        onChange={setPassword}
        disabled={sending}
        autoFocus
      />
      {error !== null && <Alert severity="error">{error}</Alert>}
    </FormDialog>
  )
}

// Queued secret values that only an earlier master password opens, with the way to type it. It
// works whether or not old backups exist and after Continue without it at the login prompt.
export default function EarlierPasswordBox({ entries }: { entries: QueueEntry[] }) {
  const [asking, setAsking] = useState(false)
  const [opened, setOpened] = useState<string | null>(null)
  const waiting = entries.filter((entry) => entry.needsEarlierPassword).length
  return (
    <>
      {waiting > 0 && (
        <Alert
          severity="warning"
          sx={{ mb: 2 }}
          action={
            <Button color="inherit" size="small" onClick={() => setAsking(true)}>
              Earlier master password
            </Button>
          }
        >
          {waiting === 1 ? '1 entry holds a secret value' : `${waiting} entries hold secret values`} queued before your
          master password changed. Type an earlier master password to write them.
        </Alert>
      )}
      {opened !== null && (
        <Alert severity="success" sx={{ mb: 2 }} onClose={() => setOpened(null)}>
          {opened}
        </Alert>
      )}
      {asking && (
        <EarlierPasswordForm
          onClose={() => setAsking(false)}
          onOpened={(text) => {
            setAsking(false)
            setOpened(text)
          }}
        />
      )}
    </>
  )
}
