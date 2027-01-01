import { Box, Stack, Typography } from '@mui/material'
import CheckRounded from '@mui/icons-material/CheckRounded'
import { useQuery } from '@tanstack/react-query'
import { getProductListing } from '../api/endpoints'
import type { Billing } from '../api/types'
import { formatCents, formatEstimate } from '../utils/money'
import { useBilling } from './billing/useBilling'

function whoPays(billing: Billing, covered: boolean): string {
  if (covered) return `Freepod is free for now: your allowance of ${formatCents(billing.allowance_cents)} a month pays for it.`
  if (billing.credit_left_cents > 0) return `Your credit of ${formatCents(billing.credit_left_cents)} pays for it.`
  return "Freepod is free for now, so you don't pay for it."
}

/** What an app typically costs, what it offers, and what pays for it. */
export function AppOffer({ productId, userId }: { productId: number; userId: number }) {
  const listing = useQuery({
    queryKey: ['product-listing', productId],
    queryFn: () => getProductListing(productId),
  })
  const billing = useBilling(userId)
  if (!listing.data) return null

  const { features, typical_cost_cents: cost, free_allowance: covered } = listing.data
  const sentence = [cost && "That's a typical month.", billing.data && whoPays(billing.data, covered)].filter(Boolean).join(' ')
  if (!sentence && features.length === 0) return null

  return (
    <Stack
      component="section"
      aria-label="About this app"
      spacing={1.25}
      sx={{ mb: 3, px: 2.5, py: 2, border: 1, borderColor: 'divider', borderRadius: '12px', bgcolor: 'action.hover' }}
    >
      {cost && <Typography variant="h6" color="primary">About {formatEstimate(cost)}/mo</Typography>}
      {features.length > 0 && (
        <Box
          component="ul"
          aria-label="Features"
          sx={{ m: 0, p: 0, listStyle: 'none', display: 'grid', gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' }, columnGap: 3, rowGap: 0.75 }}
        >
          {features.map((feature) => (
            <Stack key={feature.title} component="li" direction="row" spacing={1} alignItems="center">
              <CheckRounded sx={{ fontSize: 18, color: 'primary.main' }} />
              <Typography variant="body2">{feature.title}</Typography>
            </Stack>
          ))}
        </Box>
      )}
      {sentence && <Typography variant="body2" color="text.secondary">{sentence}</Typography>}
    </Stack>
  )
}
