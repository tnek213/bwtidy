import { fireEvent, screen } from '@testing-library/react'
import { expect, test, vi } from 'vitest'
import { renderWithQuery } from '../test-utils.tsx'
import MoreMenu from './MoreMenu.tsx'

// The menu and its invisible backdrop, which would take the page's clicks while they stay.
function menuParts(container: HTMLElement) {
  return container.ownerDocument.querySelectorAll('.MuiMenu-root, .MuiBackdrop-root')
}

function openMenu() {
  fireEvent.click(screen.getByRole('button', { name: 'More actions' }))
  expect(screen.getByRole('menu')).toBeInTheDocument()
}

test('choosing Settings removes the menu and its backdrop at once', () => {
  const onSettings = vi.fn()
  const { container } = renderWithQuery(<MoreMenu account={null} onSettings={onSettings} onAbout={vi.fn()} />)
  openMenu()

  fireEvent.click(screen.getByRole('menuitem', { name: 'Settings' }))

  expect(onSettings).toHaveBeenCalledOnce()
  expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  expect(menuParts(container)).toHaveLength(0)
})

test('Escape closes the menu without leaving its backdrop', () => {
  const { container } = renderWithQuery(<MoreMenu account={null} onSettings={vi.fn()} onAbout={vi.fn()} />)
  openMenu()

  fireEvent.keyDown(screen.getByRole('menu'), { key: 'Escape' })

  expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  expect(menuParts(container)).toHaveLength(0)
})
