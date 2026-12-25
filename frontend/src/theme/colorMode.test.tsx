import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { appTheme, COLOR_MODE_COOKIE, ColorModeProvider, useColorMode } from './colorMode.tsx'

function stubMatchMedia(dark: boolean) {
  vi.stubGlobal(
    'matchMedia',
    vi.fn((query: string) => ({
      matches: query.includes('dark') && dark,
      media: query,
      onchange: null,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      addListener: vi.fn(),
      removeListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })),
  )
}

function clearCookie() {
  document.cookie = `${COLOR_MODE_COOKIE}=; Path=/; Max-Age=0`
}

function Probe() {
  const { mode, setting, setSetting } = useColorMode()
  return (
    <>
      <p>
        mode: {mode}, setting: {setting}
      </p>
      <button type="button" onClick={() => setSetting('light')}>
        Light
      </button>
      <button type="button" onClick={() => setSetting('dark')}>
        Dark
      </button>
      <button type="button" onClick={() => setSetting('system')}>
        System
      </button>
    </>
  )
}

function renderProbe() {
  return render(
    <ColorModeProvider>
      <Probe />
    </ColorModeProvider>,
  )
}

function shown(): string {
  return screen.getByText(/^mode:/).textContent ?? ''
}

describe('ColorModeProvider', () => {
  beforeEach(clearCookie)
  afterEach(() => {
    clearCookie()
    vi.unstubAllGlobals()
  })

  it('follows a dark OS without a cookie, as the system setting', () => {
    stubMatchMedia(true)
    renderProbe()
    expect(shown()).toBe('mode: dark, setting: system')
  })

  it('follows a light OS without a cookie, as the system setting', () => {
    stubMatchMedia(false)
    renderProbe()
    expect(shown()).toBe('mode: light, setting: system')
  })

  it('lets the cookie win over the OS', () => {
    stubMatchMedia(true)
    document.cookie = `${COLOR_MODE_COOKIE}=light; Path=/`
    renderProbe()
    expect(shown()).toBe('mode: light, setting: light')
  })

  it('counts an unknown cookie value as system', () => {
    stubMatchMedia(true)
    document.cookie = `${COLOR_MODE_COOKIE}=purple; Path=/`
    renderProbe()
    expect(shown()).toBe('mode: dark, setting: system')
  })

  it('writes the cookie for Light and Dark', () => {
    stubMatchMedia(false)
    const setter = vi.spyOn(document, 'cookie', 'set')
    renderProbe()
    fireEvent.click(screen.getByRole('button', { name: 'Dark' }))
    expect(shown()).toBe('mode: dark, setting: dark')
    expect(document.cookie).toContain(`${COLOR_MODE_COOKIE}=dark`)
    const written = String(setter.mock.calls.at(-1)?.[0])
    expect(written).toContain('Path=/')
    expect(written).toContain('SameSite=Lax')
    expect(written).toContain('Max-Age=31536000')
    fireEvent.click(screen.getByRole('button', { name: 'Light' }))
    expect(shown()).toBe('mode: light, setting: light')
    expect(document.cookie).toContain(`${COLOR_MODE_COOKIE}=light`)
    setter.mockRestore()
  })

  it('deletes the cookie for System and follows the OS again', () => {
    stubMatchMedia(true)
    document.cookie = `${COLOR_MODE_COOKIE}=light; Path=/`
    const setter = vi.spyOn(document, 'cookie', 'set')
    renderProbe()
    expect(shown()).toBe('mode: light, setting: light')
    fireEvent.click(screen.getByRole('button', { name: 'System' }))
    expect(shown()).toBe('mode: dark, setting: system')
    expect(document.cookie).not.toContain(COLOR_MODE_COOKIE)
    const written = String(setter.mock.calls.at(-1)?.[0])
    expect(written).toContain('Path=/')
    expect(written).toContain('Max-Age=0')
    setter.mockRestore()
  })
})

describe('appTheme', () => {
  it('rings the keyboard focus of every button in the text color, inside a menu, list or tab', () => {
    for (const mode of ['light', 'dark'] as const) {
      const theme = appTheme(mode, 'normal')
      const ring = (name: 'MuiButtonBase' | 'MuiMenuItem' | 'MuiTab') => {
        const root = theme.components?.[name]?.styleOverrides?.root
        return typeof root === 'function' ? root({ theme, ownerState: {} } as never) : undefined
      }
      expect(ring('MuiButtonBase')).toEqual({
        '&.Mui-focusVisible': { outline: `2px solid ${theme.palette.text.primary}`, outlineOffset: 2 },
      })
      expect(ring('MuiMenuItem')).toEqual({
        '&.Mui-focusVisible': { outline: `2px solid ${theme.palette.text.primary}`, outlineOffset: -2 },
      })
      expect(ring('MuiTab')).toEqual({
        '&.Mui-focusVisible': { outline: `2px solid ${theme.palette.text.primary}`, outlineOffset: -2 },
      })
    }
  })

  it('gives an idle field a contrasting border in both modes', () => {
    const border = (mode: 'light' | 'dark') =>
      appTheme(mode, 'normal').components?.MuiOutlinedInput?.styleOverrides?.notchedOutline
    expect(border('light')).toEqual({ borderColor: 'rgba(0, 0, 0, 0.45)' })
    expect(border('dark')).toEqual({ borderColor: 'rgba(255, 255, 255, 0.4)' })
  })

  it('picks button text for AA contrast and a lighter red in the dark mode', () => {
    const dark = appTheme('dark', 'normal')
    expect(dark.palette.contrastThreshold).toBe(4.5)
    expect(dark.palette.error.main).toBe('#e57373')
    expect(dark.palette.getContrastText(dark.palette.error.main)).toBe('rgba(0, 0, 0, 0.87)')
    expect(appTheme('light', 'normal').palette.error.main).toBe('#d32f2f')
  })
})
