import { Box, Typography } from '@mui/material'
import type { BilledMonth } from '../../api/types'
import { formatCents } from '../../utils/money'
import { fg } from '../landing/landingTokens'
import { BillingSection } from './BillingSection'
import { billedMonth } from './billingDates'

/** What a closed month's bills add up to. */
export function MonthTotals({ month }: { month: BilledMonth }) {
  const accounts = month.not_charged_accounts
  const totals = [
    { label: 'Bills', value: String(month.bills) },
    { label: 'Used', value: formatCents(month.used_cents) },
    { label: 'Free allowance', value: formatCents(month.allowance_cents) },
    { label: 'Credit', value: formatCents(month.credit_cents) },
    {
      label: 'Not charged',
      value: formatCents(month.not_charged_cents),
      note: accounts > 0 ? `${accounts} ${accounts === 1 ? 'account' : 'accounts'}` : undefined,
    },
  ]
  return (
    <BillingSection title={`Bills for ${billedMonth(month.period_end)}`}>
      <Box component="dl" sx={{ m: 0, display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(120px, 1fr))', gap: 2, maxWidth: 860 }}>
        {totals.map(({ label, value, note }) => (
          <Box key={label}>
            <Typography component="dt" sx={{ fontSize: 12.5, color: fg.faint }}>{label}</Typography>
            <Typography component="dd" sx={{ m: 0, fontSize: 24, fontWeight: 600, letterSpacing: '-0.01em' }}>{value}</Typography>
            {note && <Typography component="dd" sx={{ m: 0, fontSize: 14, color: fg.muted }}>{note}</Typography>}
          </Box>
        ))}
      </Box>
    </BillingSection>
  )
}
