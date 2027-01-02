import { Alert, Box, Stack } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { listDeployments } from '../../api/endpoints'
import { useAuth } from '../../state/AuthContext'
import { BillingNotice } from './BillingNotice'
import { Bills } from './Bills'
import { ThisMonth } from './ThisMonth'
import { useBilling } from './useBilling'
import { WhatsLeft } from './WhatsLeft'

/** Account → Billing: this month so far, what is left to pay for it, and the bills. */
export function BillingPanel() {
  const { user } = useAuth()
  const billing = useBilling(user?.id)
  const deployments = useQuery({
    queryKey: ['deployments', user?.id],
    queryFn: () => listDeployments(user!.id),
    enabled: Boolean(user?.id),
  })
  const existing = deployments.data && new Set(deployments.data.map((d) => d.id))

  if (billing.isError) return <Alert severity="error">Your billing couldn't be loaded. Try again later.</Alert>
  if (!user || !billing.data) return null

  return (
    <Stack spacing={2.5}>
      <BillingNotice userId={user.id} deployments={deployments.data ?? []} />
      <Box sx={{ display: 'grid', gridTemplateColumns: { xs: 'minmax(0, 1fr)', lg: 'minmax(0, 1fr) 360px' }, gap: 2.5, alignItems: 'start' }}>
        <Stack spacing={2.5} sx={{ minWidth: 0 }}>
          <ThisMonth billing={billing.data} existing={existing} />
          <Bills userId={user.id} monthEnd={billing.data.month_end} existing={existing} />
        </Stack>
        <WhatsLeft billing={billing.data} />
      </Box>
    </Stack>
  )
}

export default BillingPanel
