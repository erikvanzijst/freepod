import { Link } from '@mui/material'
import { Link as RouterLink } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { getUsage, getUsageCsv, listDeployments } from '../api/endpoints'
import { useAuth } from '../state/AuthContext'
import { UsageExplorer, type UsageBreakdownOption } from './usage/UsageExplorer'
import { byResource, deploymentLabeler } from './usage/usageBreakdowns'

/**
 * What the account's deployments cost, per period. Figures are estimates from
 * the usage ledger, priced at the rate in effect for each hour.
 */
export function UsagePanel() {
  const { user } = useAuth()
  const deploymentsQuery = useQuery({
    queryKey: ['deployments', user?.id],
    queryFn: () => listDeployments(user!.id),
    enabled: Boolean(user?.id),
  })

  // Oldest first: a deployment keeps its color for as long as it exists.
  const deployments = [...(deploymentsQuery.data ?? [])].sort((a, b) =>
    a.created_at.localeCompare(b.created_at),
  )
  const hostnames = new Map(deployments.map((d) => [d.id, d.hostname ?? d.name]))
  const breakdowns: UsageBreakdownOption[] = [
    {
      dimension: 'deployment',
      label: 'By app',
      heading: 'App',
      keyColumn: 'deployment_id',
      labeler: (report) => {
        const fromReport = deploymentLabeler(report)
        return (id) => hostnames.get(id) ?? `${fromReport(id)} (deleted)`
      },
      order: () => deployments.map((d) => d.id),
    },
    byResource,
  ]

  return (
    <UsageExplorer
      title="Usage"
      description={
        <>
          What your apps used, and what it costs. Measured hourly; times are UTC and amounts exclude VAT. Your free
          allowance and credit aren't taken off here. See{' '}
          <Link component={RouterLink} to="/settings/billing" sx={{ color: 'primary.light' }}>Billing</Link> for what
          you pay.
        </>
      }
      scope={['user', user?.id]}
      enabled={Boolean(user?.id)}
      fetchReport={(query) => getUsage(user!.id, query)}
      fetchCsv={(query) => getUsageCsv(user!.id, query)}
      csvGroupBy={['deployment', 'metric']}
      csvName="freepod-usage"
      breakdowns={breakdowns}
    />
  )
}

export default UsagePanel
