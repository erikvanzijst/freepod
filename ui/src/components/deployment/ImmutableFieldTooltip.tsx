import type { ReactNode } from 'react'
import { Box, Tooltip } from '@mui/material'

/** Explains, on hover, why a setting chosen at deploy time stays locked. */
export function ImmutableFieldTooltip({ label, children }: { label: string; children: ReactNode }) {
  return (
    <Tooltip title={`${label} was chosen when this app was deployed and cannot be changed`} placement="bottom-start" describeChild>
      <Box>{children}</Box>
    </Tooltip>
  )
}
