import {
  Alert,
  AlertTitle,
  Box,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogContentText,
  DialogTitle,
  Link,
  Stack,
} from '@mui/material'
import { useQueryClient } from '@tanstack/react-query'
import { type FormEvent, useId, useState } from 'react'
import { reencryptOldBackups, skipOldBackups } from '../api/changeLog.ts'
import { EarlierPasswordField } from '../shared/EarlierPasswordField.tsx'
import { RESTORE_DOCS_PATH, reencryptedText } from '../shared/earlierPassword.ts'
import { refusalOf } from '../shared/generatorRules.ts'

const TITLE = 'Your master password changed'

// Asks before the old backups are left without the previous master password, and calls the skip
// route only on Continue without it.
function SkipDialog({ onClose, onSkip }: { onClose: () => void; onSkip: () => Promise<void> }) {
  const titleId = useId()
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function skip() {
    setSending(true)
    setError(null)
    try {
      await onSkip()
    } catch (caught) {
      setError(refusalOf(caught))
      setSending(false)
    }
  }

  return (
    <Dialog open onClose={onClose} aria-labelledby={titleId} fullWidth maxWidth="sm">
      <DialogTitle id={titleId}>Continue without the previous master password?</DialogTitle>
      <DialogContent>
        <DialogContentText>
          The old backups stay where they are. bwtidy cannot restore from them until you type an earlier master
          password at one of the yellow Restore buttons in the Change log. You can always restore from them by hand
          with the earlier master password, as the{' '}
          <Link href={RESTORE_DOCS_PATH} target="_blank" rel="noopener">
            restore guide
          </Link>{' '}
          describes.
        </DialogContentText>
        {error !== null && (
          <Alert severity="error" sx={{ mt: 2 }}>
            {error}
          </Alert>
        )}
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="contained" disabled={sending} onClick={() => void skip()}>
          Continue without it
        </Button>
      </DialogActions>
    </Dialog>
  )
}

// Shown after a login while the session asks for the previous master password: it changed and
// backups made before the change do not open with the current one. Later hides it until the next
// login. Its last result stays after the session stops asking, so the user sees what it did.
export default function PreviousPasswordPrompt({ ask }: { ask: boolean }) {
  const titleId = useId()
  const queryClient = useQueryClient()
  const [hidden, setHidden] = useState(false)
  const [password, setPassword] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<string | null>(null)
  const [skipping, setSkipping] = useState(false)

  if (hidden || (!ask && (result === null || skipping))) {
    return null
  }
  if (!ask) {
    return (
      <Alert severity="success" onClose={() => setHidden(true)} sx={{ borderRadius: 0 }}>
        {result}
      </Alert>
    )
  }

  async function reencrypt(event: FormEvent) {
    event.preventDefault()
    if (password === '' || sending) {
      return
    }
    setSending(true)
    setError(null)
    setResult(null)
    try {
      const answer = await reencryptOldBackups(queryClient, password)
      setResult(reencryptedText(answer))
      setPassword('')
    } catch (caught) {
      setError(refusalOf(caught))
    }
    setSending(false)
  }

  function hide() {
    setPassword('')
    setHidden(true)
  }

  async function skip() {
    await skipOldBackups(queryClient)
    hide()
  }

  return (
    <Alert severity="warning" role="region" aria-labelledby={titleId} sx={{ borderRadius: 0 }}>
      <AlertTitle id={titleId}>{TITLE}</AlertTitle>
      <Box sx={{ mb: 1 }}>
        The backups made before the change still need your previous master password. Type it to re-encrypt them with
        the current one, so that bwtidy can restore from them.
      </Box>
      <Box component="form" onSubmit={reencrypt} noValidate>
        <Stack direction="row" spacing={1} useFlexGap sx={{ alignItems: 'center', flexWrap: 'wrap' }}>
          <EarlierPasswordField
            label="Previous master password"
            value={password}
            onChange={setPassword}
            disabled={sending}
          />
          <Button type="submit" variant="contained" color="warning" disabled={password === '' || sending}>
            Re-encrypt
          </Button>
          <Button color="inherit" disabled={sending} onClick={hide}>
            Later
          </Button>
          <Button color="inherit" disabled={sending} onClick={() => setSkipping(true)}>
            Continue without it
          </Button>
        </Stack>
      </Box>
      {result !== null && (
        <Alert severity="success" sx={{ mt: 1 }}>
          {result}
        </Alert>
      )}
      {error !== null && (
        <Alert severity="error" sx={{ mt: 1 }}>
          {error}
        </Alert>
      )}
      {skipping && <SkipDialog onClose={() => setSkipping(false)} onSkip={skip} />}
    </Alert>
  )
}
