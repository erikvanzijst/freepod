import { useQuery } from '@tanstack/react-query'
import { getBilling } from '../../api/endpoints'

/** An account's current month so far. One query, shared by every place that shows it. */
export function useBilling(userId: number | undefined) {
  return useQuery({
    queryKey: ['billing', userId],
    queryFn: () => getBilling(userId!),
    enabled: userId != null,
  })
}
