import { Alert, DialogContentText } from '@mui/material'
import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { isOldBackup, reencryptOldBackups } from '../api/changeLog.ts'
import { EarlierPasswordField } from '../shared/EarlierPasswordField.tsx'
import { reencryptedText } from '../shared/earlierPassword.ts'
import { FormDialog } from '../shared/FormDialog.tsx'
import { refusalOf } from '../shared/generatorRules.ts'

interface Props {
  backup: string
  onClose: () => void
  // The backup opens with the current master password now, with what the re-encryption did.
  onOpened: (result: string) => void
}

// The Restore of a change whose backup is old asks first for an earlier master password, which
// re-encrypts every old backup it opens. It stays open while this backup is still old.
export default function EarlierPasswordDialog({ backup, onClose, onOpened }: Props) {
  const queryClient = useQueryClient()
  const [password, setPassword] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<string | null>(null)

  async function reencrypt() {
    setSending(true)
    setError(null)
    setResult(null)
    try {
      const text = reencryptedText(await reencryptOldBackups(queryClient, password))
      if (!isOldBackup(queryClient, backup)) {
        onOpened(text)
        return
      }
      setResult(text)
      setPassword('')
    } catch (caught) {
      setError(refusalOf(caught))
    }
    setSending(false)
  }

  return (
    <FormDialog
      title="Earlier master password"
      submitLabel="Re-encrypt"
      canSubmit={password !== '' && !sending}
      onClose={onClose}
      onSubmit={() => void reencrypt()}
    >
      <DialogContentText>
        Backup {backup} was made before your master password changed, so it does not open with the current one. Type an
        earlier master password to re-encrypt the old backups it opens with the current one.
      </DialogContentText>
      <EarlierPasswordField
        label="Earlier master password"
        value={password}
        onChange={setPassword}
        disabled={sending}
        autoFocus
      />
      {result !== null && (
        <Alert severity="warning">
          {result} This backup needs an even earlier master password.
        </Alert>
      )}
      {error !== null && <Alert severity="error">{error}</Alert>}
    </FormDialog>
  )
}
