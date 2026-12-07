import { Alert, AlertTitle, Link } from '@mui/material'
import { useState } from 'react'
import type { BackupReencryption } from '../api/session.ts'
import { RESTORE_DOCS_PATH } from '../shared/earlierPassword.ts'

interface Props {
  result: BackupReencryption | undefined
}

// Shown after the login that ran the one-time migration of the backups when some of them did not
// open with the current master password.
export default function BackupReencryptionAlert({ result }: Props) {
  const [closed, setClosed] = useState(false)
  if (closed || !result || result.failed.length === 0) {
    return null
  }
  return (
    <Alert severity="warning" onClose={() => setClosed(true)} sx={{ borderRadius: 0 }}>
      <AlertTitle>Backups need an earlier master password</AlertTitle>
      These backups do not open with your current master password: {result.failed.join(', ')}. The files stay where
      they are. Type an earlier master password at their yellow Restore in the Change log. You can also restore them by
      hand with the earlier password, as the{' '}
      <Link href={RESTORE_DOCS_PATH} target="_blank" rel="noopener" color="inherit">
        restore guide
      </Link>{' '}
      describes.
    </Alert>
  )
}
