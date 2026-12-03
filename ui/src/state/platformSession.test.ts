import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const FLAG = 'freepod.auth.signedIn'

async function load(edge: boolean) {
  vi.resetModules()
  vi.stubEnv('VITE_KEYCLOAK_ACCOUNT_URL', edge ? 'https://keycloak.example/realms/freepod/account' : '')
  return import('./platformSession')
}

let assign: ReturnType<typeof vi.fn>

beforeEach(() => {
  assign = vi.fn()
  vi.stubGlobal('location', { ...window.location, assign, pathname: '/apps/nextcloud', search: '?plan=3' })
})

afterEach(() => {
  window.localStorage.clear()
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
})

describe('sign-in and sign-out URLs', () => {
  it('returns to a same-host path', async () => {
    const { signInUrl } = await load(true)
    expect(signInUrl('/')).toBe('/.freepod/auth/login?rd=%2F')
    expect(signInUrl('/apps/nextcloud?plan=3')).toBe('/.freepod/auth/login?rd=%2Fapps%2Fnextcloud%3Fplan%3D3')
  })

  it('never returns to another origin', async () => {
    const { signInUrl } = await load(true)
    expect(signInUrl('https://evil.example/')).toBe('/.freepod/auth/login?rd=%2F')
    expect(signInUrl('//evil.example/')).toBe('/.freepod/auth/login?rd=%2F')
  })

  it('signs out through the verifier and forgets the session', async () => {
    const { signOut } = await load(true)
    window.localStorage.setItem(FLAG, '1')
    signOut()
    expect(assign).toHaveBeenCalledWith('/.freepod/auth/logout?rd=/')
    expect(window.localStorage.getItem(FLAG)).toBeNull()
  })
})

describe('the signed-in marker', () => {
  it('is set behind the platform edge', async () => {
    const { markSignedIn } = await load(true)
    markSignedIn()
    expect(window.localStorage.getItem(FLAG)).toBe('1')
  })

  it('is never set in local development', async () => {
    const { markSignedIn } = await load(false)
    markSignedIn()
    expect(window.localStorage.getItem(FLAG)).toBeNull()
  })
})

describe('lost-session recovery', () => {
  it('signs in again once, returning to the current page', async () => {
    const { recoverLostSession } = await load(true)
    window.localStorage.setItem(FLAG, '1')

    expect(recoverLostSession()).toBe(true)
    expect(assign).toHaveBeenCalledExactlyOnceWith('/.freepod/auth/login?rd=%2Fapps%2Fnextcloud%3Fplan%3D3')
    expect(window.localStorage.getItem(FLAG)).toBeNull()

    expect(recoverLostSession()).toBe(false)
    expect(assign).toHaveBeenCalledTimes(1)
  })

  it('leaves an anonymous visitor on the landing page', async () => {
    const { recoverLostSession } = await load(true)
    expect(recoverLostSession()).toBe(false)
    expect(assign).not.toHaveBeenCalled()
  })

  it('does nothing in local development', async () => {
    const { recoverLostSession } = await load(false)
    window.localStorage.setItem(FLAG, '1')
    expect(recoverLostSession()).toBe(false)
    expect(assign).not.toHaveBeenCalled()
  })
})

describe('the request layer', () => {
  it('recovers on a 401 when the browser had a session', async () => {
    await load(true)
    const { requestJson } = await import('../api/client')
    window.localStorage.setItem(FLAG, '1')
    vi.stubGlobal('fetch', vi.fn(async () => new Response('Sign-in required.', { status: 401 })))

    await expect(requestJson('/deployments')).rejects.toMatchObject({ status: 401 })
    expect(assign).toHaveBeenCalledExactlyOnceWith('/.freepod/auth/login?rd=%2Fapps%2Fnextcloud%3Fplan%3D3')
  })

  it('propagates a 401 without a session', async () => {
    await load(true)
    const { requestJson } = await import('../api/client')
    vi.stubGlobal('fetch', vi.fn(async () => new Response('Sign-in required.', { status: 401 })))

    await expect(requestJson('/me')).rejects.toMatchObject({ status: 401 })
    expect(assign).not.toHaveBeenCalled()
  })
})
