import { Alert, Button, Container, Paper, Stack, Typography } from '@mui/material'
import { useId, useState } from 'react'
import { acceptCookies } from '../api/account.ts'

export default function CookieNotice({ secure, onAccept }: { secure: boolean; onAccept: () => void }) {
  const noticeId = useId()
  const [declined, setDeclined] = useState(false)
  const [blocked, setBlocked] = useState(false)

  function accept() {
    if (acceptCookies(secure)) {
      onAccept()
    } else {
      setBlocked(true)
    }
  }

  return (
    <Container component="main" maxWidth="xs">
      <Paper sx={{ mt: 12, p: 4 }}>
        <Typography variant="h4" component="h1" gutterBottom>
          bwtidy
        </Typography>
        {declined ? (
          <Stack spacing={2} sx={{ alignItems: 'flex-start' }}>
            <Typography role="status">bwtidy cannot log you in without cookies.</Typography>
            <Button autoFocus variant="outlined" onClick={() => setDeclined(false)}>
              Change answer
            </Button>
          </Stack>
        ) : (
          <Stack spacing={2}>
            <Typography variant="h6" component="h2">
              Cookie notice
            </Typography>
            <Typography id={noticeId}>
              bwtidy needs cookies to log you in. It also remembers a few choices in your browser.
            </Typography>
            {blocked && <Alert severity="error">Allow cookies in your browser and try again.</Alert>}
            <Stack direction="row" spacing={1}>
              {/* The extension I still don't care about cookies clicks an element with this id, so do not rename it. */}
              <Button
                id="btn-give-cookie-consent"
                autoFocus
                variant="contained"
                aria-describedby={noticeId}
                onClick={accept}
              >
                Accept
              </Button>
              <Button
                variant="outlined"
                aria-describedby={noticeId}
                onClick={() => {
                  setBlocked(false)
                  setDeclined(true)
                }}
              >
                Decline
              </Button>
            </Stack>
          </Stack>
        )}
      </Paper>
    </Container>
  )
}
