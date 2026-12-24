// Out of sight but read by a screen reader, the way MUI hides its own labels.
export const VISUALLY_HIDDEN = {
  border: 0,
  clip: 'rect(0 0 0 0)',
  height: '1px',
  margin: '-1px',
  overflow: 'hidden',
  padding: 0,
  position: 'absolute',
  // At its own place an absolute box inside a table that scrolls sideways escapes the scroll box and widens the page.
  top: 0,
  left: 0,
  whiteSpace: 'nowrap',
  width: '1px',
} as const
