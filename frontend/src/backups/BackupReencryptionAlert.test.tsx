import { fireEvent, render, screen, within } from '@testing-library/react'
import { expect, test } from 'vitest'
import BackupReencryptionAlert from './BackupReencryptionAlert.tsx'

const FAILED = ['20200101T000000Z.zip.age', '20250606T060606Z.zip.age']

test('names every backup that needs an earlier master password and how to restore it', () => {
  render(<BackupReencryptionAlert result={{ done: 3, failed: FAILED }} />)
  const alert = screen.getByRole('alert')
  expect(alert).toHaveTextContent('Backups need an earlier master password')
  for (const name of FAILED) {
    expect(alert).toHaveTextContent(name)
  }
  expect(alert).toHaveTextContent('The files stay where they are.')
  expect(alert).toHaveTextContent('Type an earlier master password at their yellow Restore in the Change log')
  expect(alert).toHaveTextContent('restore them by hand with the earlier password')
  expect(within(alert).getByRole('link', { name: 'restore guide' })).toHaveAttribute('href', '/docs/restore/')
})

test('shows nothing without failures or without a result', () => {
  const { rerender } = render(<BackupReencryptionAlert result={{ done: 3, failed: [] }} />)
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  rerender(<BackupReencryptionAlert result={undefined} />)
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

test('can be closed', () => {
  render(<BackupReencryptionAlert result={{ done: 0, failed: FAILED.slice(0, 1) }} />)
  fireEvent.click(screen.getByRole('button', { name: 'Close' }))
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})
