import { useCallback } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import type { Deployment } from '../../api/types'

/** Puts a changed deployment in its owner's listing, and then refreshes that. */
export function useDeploymentUpdated(userId: number) {
  const queryClient = useQueryClient()
  return useCallback(
    (updated: Deployment) => {
      queryClient.setQueryData<Deployment[]>(['deployments', userId], (items) =>
        items?.map((item) => (item.id === updated.id ? updated : item)),
      )
      return queryClient.invalidateQueries({ queryKey: ['deployments'] })
    },
    [queryClient, userId],
  )
}
