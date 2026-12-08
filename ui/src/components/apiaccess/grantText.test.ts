import { describe, expect, it } from 'vitest'
import { grantAreas, grantConsequences, grantSummary, verbatimScopes } from './grantText'

describe('grantText', () => {
  it('describes App Studio’s grant', () => {
    const scopes = ['deployments:write', 'git:write']
    expect(grantAreas(scopes).map((a) => [a.area, a.label])).toEqual([
      ['Apps', 'Read and write'],
      ['GitHub', 'Read and write'],
      ['Your account', 'No access'],
    ])
    expect(grantSummary(scopes)).toBe('Manages apps · Uses your GitHub')
    expect(verbatimScopes(scopes)).toBe('deployments:write git:write')
    expect(grantConsequences(scopes, 'wedding', 'My Studio')).toEqual([
      "change wedding's code and settings, stop it, and delete it;",
      'read its settings, secrets, database password and logs;',
      'open a shell and its files with SSH keys My Studio adds.',
    ])
  })

  it('describes read-only access to apps alone', () => {
    const scopes = ['deployments:read']
    expect(grantAreas(scopes).map((a) => [a.area, a.label])).toEqual([
      ['Apps', 'Read only'],
      ['GitHub', 'No access'],
      ['Your account', 'No access'],
    ])
    expect(grantSummary(scopes)).toBe('Sees apps')
    expect(grantConsequences(scopes, 'wedding', 'Reader')).toEqual([
      "see wedding's settings, releases, builds and build logs, and its source.",
    ])
  })

  it('reads GitHub read access', () => {
    expect(grantSummary(['git:read', 'deployments:write'])).toBe('Manages apps · Reads your GitHub')
  })

  it('shows an unknown scope only verbatim', () => {
    const scopes = ['billing:write', 'git:read']
    expect(grantAreas(scopes).map((a) => a.label)).toEqual(['No access', 'Read only', 'No access'])
    expect(grantAreas(scopes).some((a) => a.description.includes('billing'))).toBe(false)
    expect(grantSummary(scopes)).toBe('Reads your GitHub')
    expect(grantConsequences(scopes, 'wedding', 'X')).toEqual([])
    expect(verbatimScopes(scopes)).toBe('billing:write git:read')
  })
})
