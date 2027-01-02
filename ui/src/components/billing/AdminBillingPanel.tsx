import { useState } from 'react'
import { Alert, Stack } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { getBillingOverview } from '../../api/endpoints'
import type { AccountBilling } from '../../api/types'
import { AccountsBilling } from './AccountsBilling'
import { GrantCreditDialog } from './GrantCreditDialog'
import { MissingBills } from './MissingBills'
import { MonthTotals } from './MonthTotals'
import { PastDateApps } from './PastDateApps'

/** Admin → Billing: the last closed month, and where every account stands. */
export function AdminBillingPanel() {
  const overview = useQuery({ queryKey: ['admin-billing'], queryFn: getBillingOverview })
  const [granting, setGranting] = useState<AccountBilling | null>(null)

  if (overview.isError) return <Alert severity="error">Billing couldn't be loaded. Try again later.</Alert>
  const month = overview.data?.last_month
  return (
    <Stack spacing={2.5}>
      {month && month.missing > 0 && <MissingBills month={month} />}
      {month && <MonthTotals month={month} />}
      {overview.data && overview.data.past_date.length > 0 && <PastDateApps apps={overview.data.past_date} />}
      <AccountsBilling overview={overview.data} loading={overview.isLoading} onGrant={setGranting} />
      {granting && <GrantCreditDialog account={granting} onClose={() => setGranting(null)} />}
    </Stack>
  )
}

export default AdminBillingPanel
