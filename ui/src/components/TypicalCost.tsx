import { Box } from '@mui/material'
import { formatEstimate } from '../utils/money'
import { fg } from './landing/landingTokens'

/** What an app costs in a typical month: "about €7/mo". Not every app has an estimate. */
export function TypicalCost({ cents }: { cents: number | null }) {
  if (cents === null) return <>Billed by usage</>
  return (
    <>
      about <Box component="b" sx={{ fontWeight: 600, color: fg.primary }}>{formatEstimate(cents)}</Box>/mo
    </>
  )
}
