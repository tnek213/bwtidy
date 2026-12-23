import { fireEvent, render, screen } from '@testing-library/react'
import { expect, test } from 'vitest'
import ServerVersionAlert from './ServerVersionAlert.tsx'

const WARNING =
  'Your Vaultwarden server runs 1.36.0, older than 1.37.5, the version bwtidy is tested with. Changes may fail. Update the server to be safe.'

test('shows the warning about the server', () => {
  render(<ServerVersionAlert warning={WARNING} />)
  const alert = screen.getByRole('alert')
  expect(alert).toHaveTextContent('Your server may be too old')
  expect(alert).toHaveTextContent(WARNING)
})

test('shows nothing without a warning', () => {
  render(<ServerVersionAlert warning={undefined} />)
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

test('can be closed', () => {
  render(<ServerVersionAlert warning={WARNING} />)
  fireEvent.click(screen.getByRole('button', { name: 'Close' }))
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})
