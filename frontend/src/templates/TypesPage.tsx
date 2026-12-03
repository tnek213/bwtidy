import { Box, Tab, Tabs } from '@mui/material'
import { useState } from 'react'
import { useTemplates } from '../api/templates.ts'
import ProseAlert from '../theme/ProseAlert.tsx'
import DatatypesTab from './DatatypesTab.tsx'
import { TemplatesTab } from './TemplatesTab.tsx'

function LeavesArchiveAlert() {
  const { data } = useTemplates()
  if (!data?.toolNoteLeavesArchive) {
    return null
  }
  return (
    <ProseAlert severity="info" sx={{ mb: 2 }}>
      Your bwtidy note is archived and your account has no premium. The next save here takes the note out of the
      archive, because Bitwarden does that with an item it edits without premium. Your templates and settings stay.
    </ProseAlert>
  )
}

export default function TypesPage({ onStatistics }: { onStatistics: () => void }) {
  const [tab, setTab] = useState<'templates' | 'datatypes'>('templates')
  return (
    <Box sx={{ p: 2, overflow: 'auto' }}>
      <LeavesArchiveAlert />
      <Tabs value={tab} onChange={(_, next: 'templates' | 'datatypes') => setTab(next)} sx={{ mb: 2 }}>
        <Tab value="templates" label="Templates" />
        <Tab value="datatypes" label="Datatypes" />
      </Tabs>
      {tab === 'templates' ? <TemplatesTab /> : <DatatypesTab onStatistics={onStatistics} />}
    </Box>
  )
}
