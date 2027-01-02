import { useQuery } from '@tanstack/react-query'
import { getProductListing } from '../../api/endpoints'
import type { Billing } from '../../api/types'
import { dayName } from './billingDates'
import { useBilling } from './useBilling'

export interface CantAdd {
  title: string
  /** What to do about it; `support` is linked between `before` and `after`. */
  before: string
  support?: string
  after?: string
}

function cantAdd(billing: Billing, covered: boolean | undefined, name: string): CantAdd | undefined {
  if (billing.max_apps !== null && billing.apps >= billing.max_apps) {
    return {
      title: `You have ${billing.apps} ${billing.apps === 1 ? 'app' : 'apps'}`,
      before: "That's the most an account can have. Remove one to add another, or ",
      support: 'contact support',
      after: ' if you need more.',
    }
  }
  if (covered === undefined || billing.runs === 'all' || (billing.runs === 'covered' && covered)) return undefined
  if (covered) {
    return {
      title: "This month's free allowance is used up",
      before: `You can add ${name} from ${dayName(billing.month_end)}.`,
    }
  }
  return {
    title: 'You have no credit left',
    before: `${name} needs credit to run. `,
    support: 'Contact support',
    after: " if you'd like to use it.",
  }
}

/** What an app costs and offers, and whether the allowance covers it. */
export function useProductListing(productId: number, enabled = true) {
  return useQuery({
    queryKey: ['product-listing', productId],
    queryFn: () => getProductListing(productId),
    enabled,
  })
}

/** Why an account can't add an app now; undefined if it can, or when that isn't known. */
export function useCantAdd(product: { id: number; name: string }, userId: number | undefined): CantAdd | undefined {
  const listing = useProductListing(product.id, userId != null)
  const billing = useBilling(userId)
  return billing.data && cantAdd(billing.data, listing.data?.free_allowance, product.name)
}
