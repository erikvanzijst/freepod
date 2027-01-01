import type { DeploymentStorage, StorageKind, StorageLimits } from '../../../api/types'
import { formatBytes } from '../../../utils/formatBytes'

const GB = 1024 ** 3

/** What the owner typed for each kind that they changed. */
export type LimitDraft = Partial<Record<StorageKind, string>>

const FIELDS: Record<StorageKind, keyof StorageLimits> = {
  disk: 'disk_limit_bytes',
  database: 'database_limit_bytes',
  objects: 'object_limit_bytes',
}

/** A limit as the field shows it, in GB. */
export function limitText(storage: DeploymentStorage): string {
  return String(Number((storage.limit_bytes / GB).toFixed(2)))
}

/** Why a typed limit isn't possible, if it isn't. One that is unchanged always is. */
export function limitError(storage: DeploymentStorage, text: string | undefined): string | null {
  if (text === undefined || text.trim() === limitText(storage)) return null
  if (!/^\d+$/.test(text.trim())) return 'Enter a whole number of GB.'
  const bytes = Number(text) * GB
  if (bytes < storage.limit_bytes) return `It's ${formatBytes(storage.limit_bytes)} now, and can't be lowered.`
  if (bytes > storage.max_bytes) return `You can go up to ${formatBytes(storage.max_bytes)}.`
  return null
}

/** The limits to send: only those that changed, or null if there are none or one isn't possible. */
export function changedLimits(storage: DeploymentStorage[], draft: LimitDraft): StorageLimits | null {
  const limits: StorageLimits = {}
  for (const s of storage) {
    const text = draft[s.kind]
    if (limitError(s, text)) return null
    if (text !== undefined && text.trim() !== limitText(s)) limits[FIELDS[s.kind]] = Number(text) * GB
  }
  return Object.keys(limits).length > 0 ? limits : null
}
