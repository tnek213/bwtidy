import { Alert, Box, Button, CircularProgress, Container, Paper, Stack, Typography } from '@mui/material'
import { useQueryClient } from '@tanstack/react-query'
import { type MouseEvent, useEffect, useState } from 'react'
import AboutPage from './about/AboutPage.tsx'
import FirstRunNotice from './about/FirstRunNotice.tsx'
import { onLocked } from './api/api.ts'
import AppBar, { type Page } from './appbar/AppBar.tsx'
import CommitFailureSnackbar from './appbar/CommitFailureSnackbar.tsx'
import WriteAnnouncer from './appbar/WriteAnnouncer.tsx'
import BackupReencryptionAlert from './backups/BackupReencryptionAlert.tsx'
import PreviousPasswordPrompt from './backups/PreviousPasswordPrompt.tsx'
import ChangeLogPage from './changelog/ChangeLogPage.tsx'
import GridPage from './grid/GridPage.tsx'
import AutoCommitProvider from './commit/AutoCommitProvider.tsx'
import QueuePage from './queue/QueuePage.tsx'
import { type Account, type AccountState, useAccount } from './api/account.ts'
import AccountPage from './session/AccountPage.tsx'
import BwLoginPage from './session/BwLoginPage.tsx'
import CookieNotice from './session/CookieNotice.tsx'
import LoginPage from './session/LoginPage.tsx'
import ServerVersionAlert from './session/ServerVersionAlert.tsx'
import { sessionQueryKey, useSession } from './api/session.ts'
import { useHeartbeat } from './session/useHeartbeat.ts'
import { DateFormatProvider } from './shared/DateFormat.tsx'
import { showLocked } from './shared/session.ts'
import { accountLabel, NO_ACCOUNT, reopenAccount, switchAccount, useOtherTabs } from './shared/account.ts'
import SettingsPage from './settings/SettingsPage.tsx'
import StatisticsPage from './statistics/StatisticsPage.tsx'
import TypesPage from './templates/TypesPage.tsx'
import { focusRing } from './theme/colorMode.tsx'

// A 401 locks the page. The gateway's "No account" means the worker is gone (its session
// ended, the gateway restarted), so the account is opened again and the page shows what the
// gateway knows: the unlock or the Bitwarden login, whose click starts the next worker.
function useLockedHandler() {
  const queryClient = useQueryClient()
  useEffect(
    () =>
      onLocked((detail) => {
        showLocked(queryClient)
        if (detail === NO_ACCOUNT) {
          void reopenAccount(queryClient).then((ready) => {
            if (ready) {
              void queryClient.invalidateQueries({ queryKey: sessionQueryKey })
            }
          })
        }
      }),
    [queryClient],
  )
}

const MAIN_ID = 'main'

// Hidden until it has the focus (WCAG 2.4.1). The click focuses the main element itself, so the
// address keeps no hash.
function SkipLink() {
  return (
    <Box
      component="a"
      href={`#${MAIN_ID}`}
      onClick={(event: MouseEvent) => {
        event.preventDefault()
        document.getElementById(MAIN_ID)?.focus()
      }}
      sx={(theme) => ({
        position: 'absolute',
        left: theme.spacing(1),
        top: theme.spacing(1),
        zIndex: theme.zIndex.appBar + 1,
        px: 2,
        py: 1,
        bgcolor: 'background.paper',
        color: 'text.primary',
        borderRadius: 1,
        boxShadow: 4,
        typography: 'body1',
        '&:not(:focus)': {
          clip: 'rect(0 0 0 0)',
          clipPath: 'inset(50%)',
          height: '1px',
          width: '1px',
          overflow: 'hidden',
          padding: 0,
          whiteSpace: 'nowrap',
        },
        '&:focus': focusRing(theme, 2),
      })}
    >
      Skip to main content
    </Box>
  )
}

function Shell({ account }: { account: Account | null }) {
  const session = useSession()
  const [page, setPage] = useState<Page>('grid')

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', height: '100vh' }}>
      <SkipLink />
      <AppBar account={account} page={page} onPageChange={setPage} />
      <Box
        component="main"
        id={MAIN_ID}
        tabIndex={-1}
        sx={{ display: 'flex', flexDirection: 'column', flexGrow: 1, minHeight: 0, '&:focus': { outline: 'none' } }}
      >
        <ServerVersionAlert warning={session.data?.serverWarning} />
        <BackupReencryptionAlert result={session.data?.backupReencryption} />
        <PreviousPasswordPrompt ask={session.data?.askPreviousPassword === true} />
        {page === 'grid' && <GridPage />}
        {page === 'types' && <TypesPage onStatistics={() => setPage('statistics')} />}
        {page === 'queue' && <QueuePage />}
        {page === 'changeLog' && <ChangeLogPage />}
        {page === 'settings' && <SettingsPage />}
        {page === 'statistics' && <StatisticsPage />}
        {page === 'about' && <AboutPage />}
        <WriteAnnouncer />
      </Box>
      <CommitFailureSnackbar />
    </Box>
  )
}

function Loading() {
  return (
    <Box component="main" sx={{ display: 'flex', justifyContent: 'center', mt: 12 }}>
      <CircularProgress aria-label="Loading" />
    </Box>
  )
}

// The account under the unlock and the Bitwarden login, with the way to another one.
function AccountLine({ account }: { account: Account }) {
  const queryClient = useQueryClient()
  return (
    <Stack direction="row" sx={{ justifyContent: 'center', alignItems: 'center', gap: 1, mt: 2 }}>
      <Typography variant="body2" color="text.secondary">
        Account {accountLabel(account)}
      </Typography>
      <Button size="small" onClick={() => void switchAccount(queryClient, false)}>
        Switch account
      </Button>
    </Stack>
  )
}

// What the account's worker shows: the unlock, the Bitwarden login or the app.
function SessionApp({ account }: { account: Account | null }) {
  const session = useSession()
  const unlocked = session.data?.state === 'unlocked'
  useHeartbeat(unlocked)

  if (session.isPending) {
    return <Loading />
  }
  if (unlocked) {
    return (
      <AutoCommitProvider>
        <DateFormatProvider>
          <Shell account={account} />
        </DateFormatProvider>
      </AutoCommitProvider>
    )
  }
  const bwLogin = session.data?.bwLogin
  const page =
    bwLogin?.loggedIn === false ? (
      <BwLoginPage bwLogin={bwLogin} notice={<FirstRunNotice />} />
    ) : (
      <LoginPage notice={<FirstRunNotice />} />
    )
  return (
    <Box component="main">
      {page}
      {account !== null && <AccountLine account={account} />}
    </Box>
  )
}

function AccountApp({ account }: { account: Exclude<AccountState, { kind: 'consent' }> }) {
  useLockedHandler()
  useOtherTabs()

  switch (account.kind) {
    case 'busy':
      return <Loading />
    case 'none':
      return (
        <Box component="main">
          <AccountPage error={account.error} notice={<FirstRunNotice />} />
        </Box>
      )
    case 'ready':
      return <SessionApp account={account.account} />
    case 'single':
      return <SessionApp account={null} />
  }
}

export default function App() {
  const account = useAccount()
  if (account.isPending || (account.isFetching && account.data?.kind === 'consent')) {
    return <Loading />
  }
  if (account.isError) {
    return (
      <Container component="main" maxWidth="xs">
        <Paper sx={{ mt: 12, p: 4 }}>
          <Typography variant="h4" component="h1" gutterBottom>
            bwtidy
          </Typography>
          <Alert severity="error">Could not reach bwtidy</Alert>
          <Button variant="contained" sx={{ mt: 2 }} onClick={() => void account.refetch()}>
            Try again
          </Button>
        </Paper>
      </Container>
    )
  }
  if (account.data.kind === 'consent') {
    return <CookieNotice secure={account.data.secure} onAccept={() => void account.refetch()} />
  }
  return <AccountApp account={account.data} />
}
