import { useCallback } from 'react'
import { useSearchParams } from 'react-router-dom'

/** The query that asks a page to open its install flow, e.g. after sign-up. */
export const INSTALL_SEARCH = '?install=1'

/**
 * An install requested on the current page through `?install=1`, kept in the
 * URL so it survives the sign-up round trip. `request` opens it in place and
 * `clear` drops it.
 */
export function useInstallRequest() {
  const [params, setParams] = useSearchParams()

  const update = useCallback(
    (open: boolean) =>
      setParams(
        (current) => {
          const next = new URLSearchParams(current)
          if (open) next.set('install', '1')
          else next.delete('install')
          return next
        },
        { replace: true },
      ),
    [setParams],
  )
  const request = useCallback(() => update(true), [update])
  const clear = useCallback(() => update(false), [update])

  return { requested: params.has('install'), request, clear }
}
