import type { Deployment, DeploymentStorage, StorageKind } from '../../../api/types'
import { formatBytes, formatBytesOf } from '../../../utils/formatBytes'
import type { Tone } from '../deploymentView'

const WARN = 80
const FULL = 100

export const STORAGE_NAMES: Record<StorageKind, string> = {
  disk: 'Disk',
  database: 'Database',
  objects: 'Object storage',
}

export function isFull(storage: DeploymentStorage): boolean {
  return (storage.percent ?? 0) >= FULL
}

export function canRaise(storage: DeploymentStorage): boolean {
  return storage.max_bytes > storage.limit_bytes
}

export function storageTone(storage: DeploymentStorage): Tone | null {
  if (isFull(storage)) return 'problem'
  return (storage.percent ?? 0) >= WARN ? 'waiting' : null
}

/** "8.1 of 10 GB", or only the limit for what was never measured. */
export function storageAmount({ used_bytes, limit_bytes, ...rest }: DeploymentStorage): string {
  if (used_bytes === null) return formatBytes(limit_bytes)
  // A file system holds a little less than its limit, which would look like room left.
  const used = isFull({ used_bytes, limit_bytes, ...rest }) ? Math.max(used_bytes, limit_bytes) : used_bytes
  return formatBytesOf(used, limit_bytes)
}

/** What the row says next to the status: the fullest storage, once it is nearly full. */
export function storageNotice(deployment: Deployment): { label: string; tone: Tone } | null {
  const [fullest] = [...(deployment.storage ?? [])].sort((a, b) => (b.percent ?? 0) - (a.percent ?? 0))
  const tone = fullest && storageTone(fullest)
  if (!tone) return null
  const name = STORAGE_NAMES[fullest.kind]
  return { tone, label: isFull(fullest) ? `${name} full` : `${name} ${fullest.percent}% full` }
}

/** What a full app's owner can do about it, for the fullest kind of storage. */
export function fullExplanation(appName: string, storage: DeploymentStorage[], running: boolean): string | null {
  const full = storage.filter(isFull)
  if (full.length === 0) return null
  const data = full.every((s) => s.kind === 'database') ? 'data' : 'files'
  const wayOut = full.some(canRaise)
    ? `Raise the limit to give it more room, or delete ${data} you no longer need.`
    : `To make room, delete ${data} you no longer need, or contact support.`
  return `${appName} ${running ? "is still running, but it can't" : "can't"} save anything new. ${wayOut}`
}
