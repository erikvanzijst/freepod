import { createContext, useContext, useCallback, useEffect, useState } from 'react'
import type { PropsWithChildren } from 'react'
import type { User } from '../api/types'
import { getMe } from '../api/endpoints'
import { useAuthHeaders } from './useAuthEmail'
import { behindPlatformEdge, markSignedIn } from './platformSession'

interface AuthState {
  user: User | null
  loading: boolean
  email: string
  setEmail: (email: string) => void
}

const AuthContext = createContext<AuthState>({
  user: null,
  loading: true,
  email: '',
  setEmail: () => {},
})

export function useAuth() {
  return useContext(AuthContext)
}

export function AuthProvider({ children }: PropsWithChildren) {
  const { email, setEmail } = useAuthHeaders()
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(true)

  const tryGetMe = useCallback(async () => {
    setLoading(true)
    try {
      const me = await getMe()
      markSignedIn()
      setUser(me)
    } catch {
      // Anonymous: render the public landing page. A browser that had a
      // session signs in again from the request layer instead (platformSession).
      // In local development /api/me answers 404 without the email header.
      setUser(null)
    } finally {
      setLoading(false)
    }
  }, [])

  // On mount and whenever email changes, try /api/me.
  // In local development, skip the call when no email is set — show the dialog.
  useEffect(() => {
    if (!behindPlatformEdge && !email) {
      setUser(null)
      setLoading(false)
      return
    }
    tryGetMe()
  }, [email, tryGetMe])

  const handleSetEmail = useCallback(
    (newEmail: string) => {
      setEmail(newEmail)
      // The useEffect above will re-trigger tryGetMe when email changes
    },
    [setEmail],
  )

  return (
    <AuthContext.Provider value={{ user, loading, email, setEmail: handleSetEmail }}>
      {children}
    </AuthContext.Provider>
  )
}
