import { Alert } from '@mui/material'
import type { BilledMonth } from '../../api/types'
import { billedMonth, dayAndTime } from './billingDates'

/** That bills are still to be made, and what they wait for. */
export function MissingBills({ month }: { month: BilledMonth }) {
  const { behind, missing } = month
  const name = billedMonth(month.period_end)
  if (behind.length === 0) {
    return (
      <Alert severity="info">
        {missing === 1 ? `1 bill for ${name} is` : `${missing} bills for ${name} are`} still to be made.
      </Alert>
    )
  }
  const usage = behind.map((source) => source.usage).join(' and ')
  const recorded = behind.flatMap((source) => source.recorded_through ?? []).sort()[0]
  return (
    <Alert severity="warning">
      {name} can't be billed yet: {usage} {behind.length === 1 ? 'is' : 'are'} behind
      {recorded && `, recorded up to ${dayAndTime(recorded)}`}.{' '}
      {missing === 1 ? '1 account is' : `${missing} accounts are`} waiting.
    </Alert>
  )
}
