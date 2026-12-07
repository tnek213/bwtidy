import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import App from '../App.tsx'
import { jsonResponse, mockFetch, renderWithQuery, textSecurity } from '../test-utils.tsx'

afterEach(() => {
  vi.unstubAllGlobals()
})

const PROMPT = 'Your master password changed'

// An unlocked app whose session asks for the previous master password until ask() says otherwise.
function mockApp(ask: () => boolean, routes: Record<string, (init: RequestInit) => Response> = {}) {
  return mockFetch({
    'GET /api/session': () => jsonResponse(200, { state: 'unlocked', mcpEnabled: false, askPreviousPassword: ask() }),
    'GET /api/queue?status=pending': () => jsonResponse(200, []),
    'GET /api/grid': () => jsonResponse(200, { columns: [], rows: [] }),
    ...routes,
  })
}

function postsTo(fetchMock: ReturnType<typeof mockFetch>, path: string) {
  return fetchMock.mock.calls.filter(([input, init]) => String(input) === path && init?.method === 'POST')
}

async function openPrompt() {
  renderWithQuery(<App />)
  return screen.findByRole('region', { name: PROMPT })
}

function typePassword(prompt: HTMLElement, value: string) {
  fireEvent.change(within(prompt).getByLabelText('Previous master password'), { target: { value } })
}

test('the prompt shows while the session asks, with a masked field that password managers skip', async () => {
  mockApp(() => true)
  const prompt = await openPrompt()

  expect(prompt).toHaveTextContent('The backups made before the change still need your previous master password.')
  const field = within(prompt).getByLabelText('Previous master password')
  expect(field).toHaveAttribute('type', 'text')
  expect(field).toHaveAttribute('autocomplete', 'off')
  expect(field).toHaveAttribute('data-1p-ignore', 'true')
  expect(textSecurity(field)).toBe('disc')
  for (const name of ['Re-encrypt', 'Later', 'Continue without it']) {
    expect(within(prompt).getByRole('button', { name })).toBeInTheDocument()
  }
})

test('no prompt when the session does not ask', async () => {
  mockApp(() => false)
  renderWithQuery(<App />)
  await screen.findByRole('button', { name: 'Log out' })
  expect(screen.queryByRole('region', { name: PROMPT })).not.toBeInTheDocument()
})

test('Re-encrypt sends the password and says what it did while old backups are left', async () => {
  const fetchMock = mockApp(() => true, {
    'POST /api/backups/earlier-password': () => jsonResponse(200, { reencrypted: 3, left: 2 }),
  })
  const prompt = await openPrompt()

  typePassword(prompt, 'old secret')
  fireEvent.click(within(prompt).getByRole('button', { name: 'Re-encrypt' }))

  expect(
    await within(prompt).findByText(
      'Re-encrypted 3 backups with the current master password. 2 old backups are left.',
    ),
  ).toBeInTheDocument()
  const [post] = postsTo(fetchMock, '/api/backups/earlier-password')
  expect(JSON.parse(String(post[1]?.body))).toEqual({ password: 'old secret' })
  expect(new Headers(post[1]?.headers).get('X-Bwtidy-Request')).toBe('1')
  expect(within(prompt).getByLabelText('Previous master password')).toHaveValue('')
})

test('the result stays when the session stops asking, until it is closed', async () => {
  let ask = true
  mockApp(() => ask, {
    'POST /api/backups/earlier-password': () => {
      ask = false
      return jsonResponse(200, { reencrypted: 1, left: 0 })
    },
  })
  const prompt = await openPrompt()

  typePassword(prompt, 'old secret')
  fireEvent.click(within(prompt).getByRole('button', { name: 'Re-encrypt' }))

  await waitFor(() => expect(screen.queryByRole('region', { name: PROMPT })).not.toBeInTheDocument())
  const done = screen.getByRole('alert')
  expect(done).toHaveTextContent('Re-encrypted 1 backup with the current master password. No old backups are left.')
  fireEvent.click(within(done).getByRole('button', { name: 'Close' }))
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

test('an error shows the detail and keeps the password', async () => {
  mockApp(() => true, {
    'POST /api/backups/earlier-password': () =>
      jsonResponse(422, { detail: 'This password opens none of the old backups.' }),
  })
  const prompt = await openPrompt()

  typePassword(prompt, 'wrong')
  fireEvent.click(within(prompt).getByRole('button', { name: 'Re-encrypt' }))

  expect(await within(prompt).findByText('This password opens none of the old backups.')).toBeInTheDocument()
  expect(within(prompt).getByLabelText('Previous master password')).toHaveValue('wrong')
})

test('Later hides the prompt without asking the backend', async () => {
  const fetchMock = mockApp(() => true)
  const prompt = await openPrompt()
  const calls = fetchMock.mock.calls.length

  fireEvent.click(within(prompt).getByRole('button', { name: 'Later' }))

  expect(screen.queryByRole('region', { name: PROMPT })).not.toBeInTheDocument()
  expect(fetchMock.mock.calls.slice(calls).some(([, init]) => init?.method === 'POST')).toBe(false)
})

test('Continue without it says what it means and skips only once confirmed', async () => {
  let ask = true
  const fetchMock = mockApp(() => ask, {
    'POST /api/backups/earlier-password/skip': () => {
      ask = false
      return jsonResponse(204)
    },
  })
  const prompt = await openPrompt()

  fireEvent.click(within(prompt).getByRole('button', { name: 'Continue without it' }))
  const dialog = await screen.findByRole('dialog', { name: 'Continue without the previous master password?' })
  expect(dialog).toHaveTextContent(
    'The old backups stay where they are. bwtidy cannot restore from them until you type an earlier master password ' +
      'at one of the yellow Restore buttons in the Change log. You can always restore from them by hand with the ' +
      'earlier master password, as the restore guide describes.',
  )
  expect(within(dialog).getByRole('link', { name: 'restore guide' })).toHaveAttribute('href', '/docs/restore/')
  expect(postsTo(fetchMock, '/api/backups/earlier-password/skip')).toHaveLength(0)

  fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  expect(postsTo(fetchMock, '/api/backups/earlier-password/skip')).toHaveLength(0)
  expect(screen.getByRole('region', { name: PROMPT })).toBeInTheDocument()

  fireEvent.click(within(prompt).getByRole('button', { name: 'Continue without it' }))
  const again = await screen.findByRole('dialog', { name: 'Continue without the previous master password?' })
  fireEvent.click(within(again).getByRole('button', { name: 'Continue without it' }))

  await waitFor(() => expect(screen.queryByRole('region', { name: PROMPT })).not.toBeInTheDocument())
  const [skip] = postsTo(fetchMock, '/api/backups/earlier-password/skip')
  expect(new Headers(skip[1]?.headers).get('X-Bwtidy-Request')).toBe('1')
  expect(skip[1]?.body).toBeUndefined()
})

test('a failed skip shows the error in the dialog', async () => {
  mockApp(() => true, {
    'POST /api/backups/earlier-password/skip': () => jsonResponse(500, { detail: 'Could not store the choice.' }),
  })
  const prompt = await openPrompt()

  fireEvent.click(within(prompt).getByRole('button', { name: 'Continue without it' }))
  const dialog = await screen.findByRole('dialog', { name: 'Continue without the previous master password?' })
  fireEvent.click(within(dialog).getByRole('button', { name: 'Continue without it' }))

  expect(await within(dialog).findByText('Could not store the choice.')).toBeInTheDocument()
})
