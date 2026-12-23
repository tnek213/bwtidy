import { Alert, AlertTitle } from '@mui/material'
import { useState } from 'react'

interface Props {
  warning: string | undefined
}

// The warning about an old Vaultwarden server, or one whose version bwtidy could not read. Each
// session mounts it anew, so it shows once per session until it is closed.
export default function ServerVersionAlert({ warning }: Props) {
  const [closed, setClosed] = useState(false)
  if (closed || !warning) {
    return null
  }
  return (
    <Alert severity="warning" onClose={() => setClosed(true)} sx={{ borderRadius: 0 }}>
      <AlertTitle>Your server may be too old</AlertTitle>
      {warning}
    </Alert>
  )
}
