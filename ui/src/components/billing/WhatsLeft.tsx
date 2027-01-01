import { Box } from '@mui/material'
import type { Billing } from '../../api/types'
import { formatCents } from '../../utils/money'
import { AmountLeft } from './AmountLeft'
import { BillingSection } from './BillingSection'
import { SmallPrint } from './SmallPrint'
import { dayName } from './billingDates'

/** What is left of the free allowance, and of the credit if the account has or used any. */
export function WhatsLeft({ billing }: { billing: Billing }) {
  const hasCredit =
    billing.credit_left_cents > 0 || billing.lines.some((l) => !l.deployment_id && l.description === 'Credit')
  const covered = billing.allowance_covers_all ? 'all your apps' : 'the apps you build yourself'
  return (
    <BillingSection title={hasCredit ? 'Allowance and credit' : 'Free allowance'}>
      <AmountLeft label={hasCredit ? 'Free allowance' : 'This month'} cents={billing.allowance_left_cents} />
      <SmallPrint mt={0.25}>
        {formatCents(billing.allowance_cents)} every month, for {covered}. The next is on {dayName(billing.month_end)}.
      </SmallPrint>
      {hasCredit && (
        <Box sx={{ mt: 2 }}>
          <AmountLeft label="Credit" cents={billing.credit_left_cents} />
          <SmallPrint mt={0.25}>For any app. What you don't use stays yours next month.</SmallPrint>
        </Box>
      )}
      <SmallPrint mt={2}>Freepod is free for now. We'll tell you at least 30 days before that changes.</SmallPrint>
    </BillingSection>
  )
}
