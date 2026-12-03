/**
 * Sign-in, sign-out and lost-session recovery through the platform edge
 * (app-auth on this host). Local development has no edge: nothing here acts
 * there.
 */

/** True when running behind the platform edge rather than in local development. */
export const behindPlatformEdge = Boolean(import.meta.env.VITE_KEYCLOAK_ACCOUNT_URL)

const SIGNED_IN_KEY = 'freepod.auth.signedIn'

/** Where sign-in starts, returning to `path`: a path on this host, never a URL. */
export function signInUrl(path: string): string {
  const safe = path.startsWith('/') && !path.startsWith('//') ? path : '/'
  return `/.freepod/auth/login?rd=${encodeURIComponent(safe)}`
}

export const SIGN_OUT_URL = '/.freepod/auth/logout?rd=/'

/** Records that this browser had a working session, after a successful identity check. */
export function markSignedIn(): void {
  if (behindPlatformEdge) window.localStorage.setItem(SIGNED_IN_KEY, '1')
}

export function clearSignedIn(): void {
  window.localStorage.removeItem(SIGNED_IN_KEY)
}

/**
 * Answers an API 401. When the browser had a session since its last
 * successful identity check, it signs in again, returning to the current page.
 * The marker is removed first, so a sign-in that comes back without a session
 * shows the landing page instead of looping. Returns whether it navigated.
 */
export function recoverLostSession(): boolean {
  if (!behindPlatformEdge || window.localStorage.getItem(SIGNED_IN_KEY) === null) return false
  clearSignedIn()
  window.location.assign(signInUrl(window.location.pathname + window.location.search))
  return true
}

/** Ends the platform session and the Keycloak session behind it. */
export function signOut(): void {
  clearSignedIn()
  window.location.assign(SIGN_OUT_URL)
}
