import { useState } from 'react'
import { Alert } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { listBills } from '../../api/endpoints'
import { BillingSection } from './BillingSection'
import { BillRow } from './BillRow'
import { SmallPrint } from './SmallPrint'
import { dayName } from './billingDates'

interface BillsProps {
  userId: number
  /** When this month ends, and the first bill comes. */
  monthEnd: string
  existing: Set<string> | undefined
}

export function Bills({ userId, monthEnd, existing }: BillsProps) {
  const [open, setOpen] = useState<string | null>(null)
  const bills = useQuery({ queryKey: ['bills', userId], queryFn: () => listBills(userId) })

  return (
    <BillingSection title="Bills">
      {bills.isError && <Alert severity="error">Your bills couldn't be loaded. Try again later.</Alert>}
      {bills.data?.length === 0 && (
        <SmallPrint>
          Your first bill comes on {dayName(monthEnd)}. We email it to you, also when there's nothing to pay.
        </SmallPrint>
      )}
      {bills.data?.map((bill) => (
        <BillRow
          key={bill.period_end}
          bill={bill}
          open={open === bill.period_end}
          existing={existing}
          onToggle={() => setOpen(open === bill.period_end ? null : bill.period_end)}
        />
      ))}
    </BillingSection>
  )
}
