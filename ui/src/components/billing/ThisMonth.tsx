import { Link } from '@mui/material'
import { Link as RouterLink } from 'react-router-dom'
import type { Billing } from '../../api/types'
import { BillingSection } from './BillingSection'
import { BillLines } from './BillLines'
import { SmallPrint } from './SmallPrint'
import { monthName } from './billingDates'

export function ThisMonth({ billing, existing }: { billing: Billing; existing: Set<string> | undefined }) {
  const notCharged = billing.lines.some((l) => !l.deployment_id && l.description === 'Not charged')
  return (
    <BillingSection
      title={`${monthName(billing.month_start)} so far`}
      action={
        <Link component={RouterLink} to="/settings/usage" sx={{ fontSize: 14, color: 'primary.light', whiteSpace: 'nowrap' }}>
          Usage per day
        </Link>
      }
    >
      {billing.lines.length === 0 ? (
        <SmallPrint>Your apps haven't used anything yet this month.</SmallPrint>
      ) : (
        <>
          <BillLines lines={billing.lines} total={{ label: 'To pay so far', cents: billing.net_cents }} existing={existing} />
          {notCharged && <SmallPrint mt={1}>We don't charge you for what your allowance and credit don't cover.</SmallPrint>}
          <SmallPrint mt={1}>Updated every hour.</SmallPrint>
        </>
      )}
    </BillingSection>
  )
}
