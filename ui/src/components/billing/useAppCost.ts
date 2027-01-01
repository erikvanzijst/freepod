import { useBilling } from './useBilling'

/** What an app cost this month, in cents; undefined while that isn't known. */
export function useAppCost(userId: number, deploymentId: string): number | undefined {
  const { data } = useBilling(userId)
  return data && (data.lines.find((line) => line.deployment_id === deploymentId)?.net_cents ?? 0)
}
