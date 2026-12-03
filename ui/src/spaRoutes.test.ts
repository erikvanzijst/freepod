import { describe, expect, it } from 'vitest'
import appSource from './App.tsx?raw'
import nginxConf from '../nginx.conf?raw'

/** The SPA's top-level route paths, joined with their nested children's. */
function spaPaths(): string[] {
  const paths: string[] = []
  const parents: string[] = []
  for (const line of appSource.split('\n')) {
    const path = line.match(/<Route path="([^"]+)"/)?.[1]
    const opens = !line.trimEnd().endsWith('/>')
    if (path && path !== '*') {
      const full = path.startsWith('/') ? path : `${parents.at(-1) ?? ''}/${path}`
      paths.push(full.replace(/:[a-z]+/g, 'x'))
      if (opens) parents.push(full)
    } else if (line.includes('<Route ') && opens) {
      parents.push(parents.at(-1) ?? '')
    } else if (line.includes('</Route>')) {
      parents.pop()
    }
  }
  return paths
}

/** Whether nginx answers `path` from a location that serves a page with 200. */
function servedWith200(path: string): boolean {
  const locations = [...nginxConf.matchAll(/location ~ (\^\S+\$) \{/g)].map((m) => new RegExp(m[1]))
  if (locations.length === 0) throw new Error('nginx.conf has no regex locations')
  return path === '/' || locations.some((location) => location.test(path))
}

describe('nginx.conf', () => {
  it('serves every route in App.tsx with 200', () => {
    const paths = spaPaths()
    expect(paths).toContain('/admin/feedback/x')
    for (const path of paths) expect(servedWith200(path), path).toBe(true)
  })

  it('does not serve unknown paths as SPA routes', () => {
    for (const path of ['/nonsense', '/settingsx', '/apps/immich/extra']) {
      expect(servedWith200(path), path).toBe(false)
    }
  })
})
