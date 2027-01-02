import type { Billing, Deployment } from '../../api/types'
import { supportMailto } from '../../content/contact'
import { formatCents } from '../../utils/money'
import { joinNames } from '../../utils/names'
import { isHeld, isPast } from '../deployment/heldApp'
import { dayAndYear, dayName } from './billingDates'

export interface Notice {
  title: string
  text: string
  action: { label: string; to: string } | { label: string; href: string }
}

const USAGE = { label: 'View usage', to: '/settings/usage' }

const byDate = (a: Deployment, b: Deployment) => a.power.kept_until!.localeCompare(b.power.kept_until!)
const appName = (d: Deployment) => d.name || d.desired_template?.product?.name || 'App'

/** Apps that need credit, when there is none. */
function keptNotice(kept: Deployment[]): Notice {
  const past = kept.filter((d) => isPast(d.power.kept_until!))
  const apps = (past.length ? past : kept).sort(byDate)
  const names = apps.map(appName)
  const one = names.length === 1
  const who = names.length > 3 ? `${names.length} apps` : joinNames(names)
  const date = dayAndYear(apps[0].power.kept_until!)
  const several = new Set(apps.map((d) => d.power.kept_until)).size > 1
  const keep = `Would you like to keep ${one ? 'it' : 'them'}? Let us know.`
  const text = past.length
    ? `${who} ${one ? 'is' : 'are'} stopped. We kept ${one ? 'it' : 'them'} until ${several ? 'at least ' : ''}${date}, and ${one ? 'it' : 'they'} can now be deleted. ${keep}`
    : `${who} ${one ? 'has' : 'have'} stopped for now, and your data is safe. ${
        several ? 'The first becomes' : one ? 'It becomes' : 'They become'
      } eligible for deletion on ${date}. ${keep}`
  return {
    title: 'Your credit is used up',
    text,
    action: {
      label: 'Contact support',
      href: supportMailto(`Keeping ${who}`, `\n\n${apps.map((d) => `${appName(d)}: ${d.hostname ?? d.id}`).join('\n')}`),
    },
  }
}

/** The one thing to tell about what pays for an account's apps, if anything. */
export function billingNotice(billing: Billing, deployments: Deployment[]): Notice | null {
  const held = deployments.filter(isHeld)
  const kept = held.filter((d) => d.power.kept_until && billing.runs !== 'all')
  if (kept.length) return keptNotice(kept)

  const waiting = held.find((d) => d.power.starts_again_at && billing.runs === 'none')
  if (waiting) {
    return {
      title: "This month's free allowance is used up",
      text: `Your apps have stopped until ${dayName(waiting.power.starts_again_at!)}, when you get a new allowance. Your data is safe.`,
      action: USAGE,
    }
  }
  if (billing.nearly_used === 'credit') {
    return {
      title: 'Your credit is almost used up',
      text: `You have ${formatCents(billing.credit_left_cents)} left. When it runs out, apps that your free allowance doesn't cover stop.`,
      action: { label: 'View billing', to: '/settings/billing' },
    }
  }
  if (billing.nearly_used === 'allowance') {
    return {
      title: "This month's free allowance is almost used up",
      text: `You have ${formatCents(billing.allowance_left_cents)} of your ${formatCents(billing.allowance_cents)} allowance left. If it runs out, your apps stop until ${dayName(billing.month_end)}. Your data is safe.`,
      action: USAGE,
    }
  }
  return null
}
