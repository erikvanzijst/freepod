import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ApiError } from '../../api/client'
import { startDeployment, stopDeployment } from '../../api/endpoints'
import type { Deployment } from '../../api/types'
import { useDeploymentUpdated } from './useDeploymentUpdated'

/** A refused stop or start, in the owner's words. */
export function powerRefusal(error: unknown, action: 'stop' | 'start'): string {
  if (error instanceof ApiError && error.status === 409) {
    if (error.code === 'under_maintenance') return "This app is under maintenance and can't be started right now."
    if (error.code === 'not_startable') return "Nothing pays for this app right now, so it can't be started."
    if (error.code === 'deployment_not_ready') return `This app can't be ${action === 'stop' ? 'stopped' : 'started'} until its current change finishes.`
    return 'This app is busy with another change. Try again shortly.'
  }
  return `Couldn't ${action} the app. Try again shortly.`
}

/** Stop and start a deployment; the owner's listing follows the change, and
 * `onUpdated` lets another view (the admin dialog) follow it too. */
export function useDeploymentPower(userId: number, deployment: Deployment, onUpdated?: (updated: Deployment) => void) {
  const queryClient = useQueryClient()
  const updateListing = useDeploymentUpdated(userId)
  const onSuccess = (updated: Deployment) => {
    onUpdated?.(updated)
    return updateListing(updated)
  }
  const stop = useMutation({ mutationFn: () => stopDeployment(userId, deployment.id), onSuccess })
  const start = useMutation({
    mutationFn: () => startDeployment(userId, deployment.id),
    onSuccess,
    onError: (error) => {
      if (error instanceof ApiError && error.code === 'not_startable') {
        void queryClient.invalidateQueries({ queryKey: ['deployments'] })
      }
    },
  })
  const error = stop.error ? powerRefusal(stop.error, 'stop') : start.error ? powerRefusal(start.error, 'start') : null
  return {
    stop: () => {
      start.reset()
      stop.mutate()
    },
    start: () => {
      stop.reset()
      start.mutate()
    },
    pending: stop.isPending || start.isPending,
    error,
  }
}
