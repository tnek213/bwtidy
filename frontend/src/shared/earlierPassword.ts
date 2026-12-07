import type { EarlierPasswordAnswer } from '../api/changeLog.ts'

// docs/restore.md on the docs site the gateway serves.
export const RESTORE_DOCS_PATH = '/docs/restore/'

function backups(count: number): string {
  return count === 1 ? '1 backup' : `${count} backups`
}

// What a re-encryption with an earlier master password did.
export function reencryptedText({ reencrypted, left }: EarlierPasswordAnswer): string {
  const done = `Re-encrypted ${backups(reencrypted)} with the current master password.`
  if (left === 0) {
    return `${done} No old backups are left.`
  }
  return `${done} ${left === 1 ? '1 old backup is' : `${left} old backups are`} left.`
}
