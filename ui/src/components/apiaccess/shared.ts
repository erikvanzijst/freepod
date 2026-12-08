import type { Deployment } from '../../api/types'

/** How many people besides the owner can open the delegate and act with its access (D7). */
export function sharedWith(d: Deployment): number {
  if (!d.auth?.enabled || d.auth.access !== 'listed') return 0
  return d.auth.listed_count ?? 0
}
