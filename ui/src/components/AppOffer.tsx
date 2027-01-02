import { Box, Link, Stack, Typography } from '@mui/material'
import CheckRounded from '@mui/icons-material/CheckRounded'
import type { Billing } from '../api/types'
import { formatCents, formatEstimate } from '../utils/money'
import { supportMailto } from '../content/contact'
import { AmberNotice } from './billing/AmberNotice'
import { useBilling } from './billing/useBilling'
import { useProductListing, type CantAdd } from './billing/useCantAdd'

function whoPays(billing: Billing, covered: boolean): string {
  if (covered && billing.allowance_left_cents > 0) return `Freepod is free for now: your allowance of ${formatCents(billing.allowance_cents)} a month pays for it.`
  return `Your credit of ${formatCents(billing.credit_left_cents)} pays for it.`
}

interface AppOfferProps {
  product: { id: number; name: string }
  userId: number
  /** Why the app can't be added, in place of what pays for it. */
  cantAdd?: CantAdd
}

/** What an app typically costs, what it offers, and what pays for it. */
export function AppOffer({ product, userId, cantAdd }: AppOfferProps) {
  const listing = useProductListing(product.id)
  const billing = useBilling(userId)

  const { features = [], typical_cost_cents: cost, free_allowance: covered = false } = listing.data ?? {}
  const pays = listing.data && billing.data && !cantAdd && whoPays(billing.data, covered)
  const sentence = [cost && "That's a typical month.", pays].filter(Boolean).join(' ')
  const offers = Boolean(sentence) || features.length > 0

  return (
    <>
      {offers && (
        <Stack
          component="section"
          aria-label="About this app"
          spacing={1.25}
          sx={{ mb: cantAdd ? 2 : 3, px: 2.5, py: 2, border: 1, borderColor: 'divider', borderRadius: '12px', bgcolor: 'action.hover' }}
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
      )}
      {cantAdd && (
        <AmberNotice title={cantAdd.title}>
          {cantAdd.before}
          {cantAdd.support && <Link href={supportMailto(`Adding ${product.name}`, '')}>{cantAdd.support}</Link>}
          {cantAdd.after}
        </AmberNotice>
      )}
    </>
  )
}
