import type { Deployment } from '../../api/types'

const today = () => new Date().toISOString().slice(0, 10)

/** Whether the platform stopped an app, or is stopping it, because nothing pays for it. */
export function isHeld(d: Deployment): boolean {
  return d.status !== 'deleting' && d.power?.desired === 'stopped' && d.power.reason === 'payment'
}

/** Whether the day has come that a new allowance starts the app again. */
export const startsSoon = (startsAgainAt: string) => startsAgainAt.slice(0, 10) <= today()

/** Whether the last day that an app is kept is over. */
export const isPast = (keptUntil: string) => keptUntil.slice(0, 10) < today()
