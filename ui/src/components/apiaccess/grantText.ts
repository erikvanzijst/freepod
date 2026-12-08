export type AccessLevel = 'write' | 'read' | 'none'

export interface GrantArea {
  area: string
  level: AccessLevel
  description: string
  label: string
}

const LABEL: Record<AccessLevel, string> = {
  write: 'Read and write',
  read: 'Read only',
  none: 'No access',
}

function level(scopes: readonly string[], prefix: 'deployments' | 'git'): AccessLevel {
  if (scopes.includes(`${prefix}:write`)) return 'write'
  if (scopes.includes(`${prefix}:read`)) return 'read'
  return 'none'
}

const APPS: Record<AccessLevel, string> = {
  write: 'Create apps. Change, stop and delete the apps listed below, and read their settings, secrets and logs.',
  read: 'See the apps listed below: their settings, releases, builds and build logs, and their source.',
  none: 'Nothing on your apps.',
}

const GITHUB: Record<AccessLevel, string> = {
  write: 'List and create repositories in your connected GitHub, and push code to them.',
  read: 'List repositories in your connected GitHub.',
  none: 'Nothing on your connected GitHub.',
}

/** What a grant allows, area by area (design D4). Unknown scope names count for nothing. */
export function grantAreas(scopes: readonly string[]): GrantArea[] {
  const apps = level(scopes, 'deployments')
  const github = level(scopes, 'git')
  return [
    { area: 'Apps', level: apps, description: APPS[apps], label: LABEL[apps] },
    { area: 'GitHub', level: github, description: GITHUB[github], label: LABEL[github] },
    {
      area: 'Your account',
      level: 'none',
      description: 'Billing, handle, terms, and the SSH keys you added yourself.',
      label: LABEL.none,
    },
  ]
}

/** The grant's scope names as the API reports them. */
export function verbatimScopes(scopes: readonly string[]): string {
  return scopes.join(' ')
}

/** One line for a delegate's row, such as "Manages apps · Uses your GitHub". */
export function grantSummary(scopes: readonly string[]): string {
  const apps = { write: 'Manages apps', read: 'Sees apps', none: null }[level(scopes, 'deployments')]
  const github = { write: 'Uses your GitHub', read: 'Reads your GitHub', none: null }[level(scopes, 'git')]
  return [apps, github].filter(Boolean).join(' · ')
}

/** What the delegate will be able to do to one chosen app, as list items. */
export function grantConsequences(scopes: readonly string[], appName: string, delegateName: string): string[] {
  switch (level(scopes, 'deployments')) {
    case 'write':
      return [
        `change ${appName}'s code and settings, stop it, and delete it;`,
        'read its settings, secrets, database password and logs;',
        `open a shell and its files with SSH keys ${delegateName} adds.`,
      ]
    case 'read':
      return [`see ${appName}'s settings, releases, builds and build logs, and its source.`]
    default:
      return []
  }
}

export function appCount(n: number): string {
  return n === 0 ? 'No apps yet' : `${n} ${n === 1 ? 'app' : 'apps'}`
}

export function keyCount(n: number): string {
  return `${n} SSH ${n === 1 ? 'key' : 'keys'}`
}
