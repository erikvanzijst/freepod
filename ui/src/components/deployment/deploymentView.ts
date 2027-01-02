import type { Deployment } from '../../api/types'
import { resolveApiPath } from '../../api/client'
import { ensureUrl } from '../../utils/format'
import { underMaintenance } from '../../utils/deploymentStatus'
import { supportMailto } from '../../content/contact'
import { dayAndYear, dayName } from '../billing/billingDates'
import { isHeld, isPast, startsSoon } from './heldApp'

export type Tone = 'ok' | 'busy' | 'waiting' | 'problem' | 'muted'

export interface DeploymentProblem {
  title: string
  message: string
  /** The raw error, for support; hidden behind "Show details". */
  details?: string
  /** A mailto link to support that names the deployment and carries `details`. */
  support?: string
}

/** A deployment in the words a non-technical user reads on its card. */
export interface DeploymentView {
  /** The deployment's own name. */
  appName: string
  iconUrl: string | null
  address: string | null
  url: string | null
  /** The app's page in the user documentation; null for products outside the catalog. */
  docsUrl: string | null
  status: { label: string; tone: Tone; hint?: string; progress: boolean }
  problem?: DeploymentProblem
  /** Why nothing pays for the app, and until when it is stopped or kept. */
  held?: DeploymentProblem
  version?: string
  /** e.g. "v1.120.2". */
  versionLabel?: string
  since: string
  openable: boolean
  canEdit: boolean
  canRemove: boolean
  /** Offered while the app is ready and meant to be running. */
  canStop: boolean
  /** Offered while the app is ready and stopped by its owner. */
  canStart: boolean
  /** Who can sign in, in words; absent unless Sign in with Freepod is on. */
  signIn?: string
  /** Whether the owner keeps the list of who can sign in (`auth.access: listed`). */
  listed: boolean
}

function docsUrl(slug: string | null | undefined): string | null {
  if (!slug) return null
  // `custom` is the developer deployment target, documented as a whole rather than as an app.
  if (slug === 'custom') return '/docs/developers'
  return `/docs/apps/products/${slug}`
}

function shortDate(iso: string): string {
  return new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })
}

function status(d: Deployment): DeploymentView['status'] {
  const applied = d.applied_template?.version
  const desired = d.desired_template?.version
  switch (d.status) {
    case 'provisioning':
      if ((d.generation ?? 1) <= 1) return { label: 'Setting up', tone: 'busy', hint: 'This usually takes a minute or two.', progress: true }
      if (desired && applied && desired !== applied) return { label: `Updating to ${desired}`, tone: 'busy', progress: true }
      return { label: 'Applying changes', tone: 'busy', progress: true }
    case 'ready':
      return readyStatus(d)
    case 'error':
      return { label: 'Needs attention', tone: 'problem', progress: false }
    case 'deleting':
      return { label: 'Removing', tone: 'muted', progress: true }
    default:
      return { label: 'Unknown', tone: 'muted', progress: false }
  }
}

/** Whether a stop or start is still being applied. */
export function powerChanging(d: Deployment): boolean {
  return Boolean(d.power && d.power.desired !== d.power.applied)
}

export type PowerPhase = 'running' | 'stopping' | 'stopped' | 'starting'

/** Where a deployment's power stands, a change still being applied included. */
export function powerPhase(d: Deployment): PowerPhase {
  const desired = d.power?.desired ?? 'running'
  const applied = d.power?.applied ?? 'running'
  if (desired === 'stopped') return applied === 'stopped' ? 'stopped' : 'stopping'
  return applied === 'stopped' ? 'starting' : 'running'
}

const POWER_LABELS: Record<PowerPhase, string> = {
  running: 'Running',
  stopping: 'Stopping',
  stopped: 'Stopped',
  starting: 'Starting',
}

/** The power phase in words, naming the reason of a stop other than the owner's own. */
export function powerLabel(d: Deployment): string {
  const label = POWER_LABELS[powerPhase(d)]
  const reason = d.power?.desired === 'stopped' ? d.power.reason : null
  return reason && reason !== 'manual' ? `${label} (${reason})` : label
}

function heldLabel(d: Deployment): string {
  const { starts_again_at: startsAgain, can_start_at: canStart } = d.power
  if (canStart) return 'Stopped'
  if (!startsAgain) return 'Stopped, credit used up'
  return startsSoon(startsAgain) ? 'Starts again soon' : `Stopped until ${dayName(startsAgain)}`
}

function held(d: Deployment): DeploymentProblem | undefined {
  if (d.status !== 'ready' || !isHeld(d) || powerPhase(d) !== 'stopped') return undefined
  const { starts_again_at: startsAgain, can_start_at: canStart, kept_until: keptUntil } = d.power
  if (canStart) {
    return {
      title: 'You stopped this app.',
      message: startsSoon(canStart)
        ? 'You have a new free allowance, and can start it again soon.'
        : `You can start it again from ${dayName(canStart)}, when you get a new free allowance.`,
    }
  }
  if (startsAgain) {
    return startsSoon(startsAgain)
      ? { title: 'You have a new free allowance.', message: 'Your data is safe, and this app starts again by itself soon.' }
      : {
          title: "This month's free allowance is used up.",
          message: `Your data is safe, and this app starts again by itself on ${dayName(startsAgain)}.`,
        }
  }
  if (!keptUntil) return undefined
  const date = dayAndYear(keptUntil)
  const keep = 'Would you like to keep it? Let us know.'
  return {
    ...(isPast(keptUntil)
      ? {
          title: 'Your credit is used up, so this app is stopped.',
          message: `We kept it until ${date}, and it can now be deleted. ${keep}`,
        }
      : {
          title: 'Your credit is used up, so this app has stopped for now.',
          message: `Your data is safe. This app becomes eligible for deletion on ${date}. ${keep}`,
        }),
    support: supportRequest(d),
  }
}

function readyStatus(d: Deployment): DeploymentView['status'] {
  if (underMaintenance(d)) {
    return {
      label: 'Maintenance',
      tone: 'waiting',
      hint: 'This app is offline for maintenance. It returns to how it was afterwards, usually within minutes.',
      progress: true,
    }
  }
  switch (powerPhase(d)) {
    case 'stopped':
      if (isHeld(d)) return { label: heldLabel(d), tone: 'waiting', progress: false }
      return { label: 'Stopped', tone: 'muted', hint: 'This app is stopped. Click start to bring it back online.', progress: false }
    case 'stopping':
      return { label: 'Stopping', tone: 'busy', progress: true }
    case 'starting':
      return { label: 'Starting', tone: 'busy', progress: true }
    case 'running':
      return { label: 'Running', tone: 'ok', progress: false }
  }
}

function supportRequest(d: Deployment): string {
  const facts = [`Deployment: ${d.id}`]
  if (d.hostname) facts.push(`Address: ${d.hostname}`)
  if (d.last_error) facts.push(`Error: ${d.last_error}`)
  // Room above the facts for the user's own words.
  return supportMailto(`Help with ${d.hostname || d.name}`, `\n\n${facts.join('\n')}`)
}

function problem(d: Deployment): DeploymentProblem | undefined {
  if (d.status === 'error') {
    return {
      title: 'Something went wrong',
      message: "Your app couldn't finish its last change. Saving its settings again might dislodge it. If not, please contact support.",
      details: d.last_error ?? undefined,
      support: supportRequest(d),
    }
  }
  return undefined
}

function signIn(d: Deployment, productName: string): string | undefined {
  if (!d.auth?.enabled) return undefined
  if (d.auth.access !== 'listed') return `Managed in ${productName}`
  const n = d.auth.listed_count ?? 0
  if (n === 0) return 'Only you'
  return `You and ${n} ${n === 1 ? 'person' : 'people'}`
}

export function deploymentView(d: Deployment): DeploymentView {
  const product = d.desired_template?.product
  const version = d.applied_template?.version ?? d.desired_template?.version ?? undefined
  const openable = Boolean(
    d.hostname &&
      !(d.status === 'deleting' || (d.status === 'provisioning' && (d.generation ?? 1) <= 1)),
  )
  const appName = d.name || product?.name || 'App'
  const iconUrl = d.icon_url ?? product?.icon_url
  return {
    appName,
    iconUrl: iconUrl ? resolveApiPath(iconUrl) : null,
    address: d.hostname,
    url: d.hostname ? ensureUrl(d.hostname) : null,
    docsUrl: docsUrl(product?.slug),
    status: status(d),
    problem: problem(d),
    held: held(d),
    version,
    versionLabel: version ? `v${version.replace(/^v/i, '')}` : undefined,
    since: shortDate(d.created_at),
    openable,
    canEdit: (d.status === 'ready' || d.status === 'error') && !underMaintenance(d),
    canRemove: d.status !== 'deleting' && d.status !== 'deleted',
    canStop: d.status === 'ready' && (d.power?.desired ?? 'running') === 'running',
    canStart: d.status === 'ready' && d.power?.desired === 'stopped' && d.power.reason === 'manual',
    signIn: signIn(d, product?.name ?? appName),
    listed: Boolean(d.auth?.enabled && d.auth.access === 'listed'),
  }
}

export const toneColor: Record<Tone, string> = {
  ok: '#22C55E',
  busy: '#38BDF8',
  waiting: '#FBBF24',
  problem: '#F87171',
  muted: '#94A3B8',
}
