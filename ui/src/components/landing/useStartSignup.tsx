import { useCallback, useState } from 'react'
import { useAuth } from '../../state/AuthContext'
import { behindPlatformEdge, signInUrl } from '../../state/platformSession'

/**
 * Drives the landing page's primary call-to-action.
 *
 * - Behind the platform edge: start the hosted sign-in/registration flow,
 *   returning to `path` (the root by default).
 * - In local dev (no proxy): open the email dialog so the SPA can attach an
 *   identity to requests; the caller navigates to `returnTo` once it is saved.
 */
export function useStartSignup() {
  const { setEmail } = useAuth()
  const [dialogOpen, setDialogOpen] = useState(false)
  // Where to land once signed in; the root unless a page asked for more.
  const [returnTo, setReturnTo] = useState('/')

  // Often wired straight to onClick, so a click event may arrive as `path`.
  const start = useCallback((path?: unknown) => {
    const target = typeof path === 'string' ? path : '/'
    if (behindPlatformEdge) {
      window.location.assign(signInUrl(target))
    } else {
      setReturnTo(target)
      setDialogOpen(true)
    }
  }, [])

  return { start, dialogOpen, setDialogOpen, setEmail, returnTo }
}

export default useStartSignup
