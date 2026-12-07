import { Checkbox, FormControlLabel, TextField } from '@mui/material'
import { useState } from 'react'
import { NO_PASSWORD_MANAGER } from './noPasswordManager.ts'

interface EarlierPasswordFieldProps {
  label: string
  value: string
  onChange: (value: string) => void
  disabled?: boolean
  autoFocus?: boolean
}

// A master password typed inside the app, masked like every secret input so that no password manager
// sees a password field to fill or to save.
export function EarlierPasswordField({ label, value, onChange, disabled = false, autoFocus = false }: EarlierPasswordFieldProps) {
  const [shown, setShown] = useState(false)
  return (
    <>
      <TextField
        label={label}
        type="text"
        size="small"
        value={value}
        disabled={disabled}
        autoFocus={autoFocus}
        onChange={(event) => onChange(event.target.value)}
        slotProps={{
          htmlInput: {
            ...NO_PASSWORD_MANAGER,
            spellCheck: false,
            autoCapitalize: 'off',
            autoCorrect: 'off',
            style: shown ? undefined : { WebkitTextSecurity: 'disc' },
          },
        }}
      />
      <FormControlLabel
        control={<Checkbox checked={shown} onChange={(event) => setShown(event.target.checked)} />}
        label="Show what I type"
      />
    </>
  )
}
