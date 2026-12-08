import { useQuery } from '@tanstack/react-query'
import { listDelegations, listDeployments, listSshKeys } from '../../api/endpoints'
import type { Deployment, SshKey } from '../../api/types'

export interface DelegateInfo {
  deployment: Deployment
  /** The ids of the deployments it can see or control. */
  selection: string[]
  keys: SshKey[]
}

export function delegateName(id: string): string {
  return `deployment:${id}`
}

/**
 * The account's delegates. `delegations` alone decides who is one, since only
 * it knows a deletion that failed; the listing supplies the rest (design D3).
 */
export function useApiAccess(userId: number | undefined) {
  const enabled = Boolean(userId)
  const deployments = useQuery({
    queryKey: ['deployments', userId],
    queryFn: () => listDeployments(userId!),
    enabled,
  })
  const delegations = useQuery({
    queryKey: ['delegations', userId],
    queryFn: () => listDelegations(userId!),
    enabled,
  })
  const keys = useQuery({
    queryKey: ['ssh-keys', userId],
    queryFn: () => listSshKeys(userId!),
    enabled,
  })

  const byId = new Map((deployments.data ?? []).map((d) => [d.id, d]))
  const delegates: DelegateInfo[] = (delegations.data?.delegates ?? [])
    .flatMap((d) => {
      const deployment = byId.get(d.deployment_id)
      if (!deployment) return []
      const name = delegateName(d.deployment_id)
      return [{ deployment, selection: d.deployments, keys: (keys.data ?? []).filter((k) => k.delegate === name) }]
    })
    .sort((a, b) => a.deployment.created_at.localeCompare(b.deployment.created_at))

  return {
    byId,
    delegates,
    deployments: deployments.data ?? [],
    isLoading: deployments.isLoading || delegations.isLoading || keys.isLoading,
    isError: deployments.isError || delegations.isError || keys.isError,
  }
}
