import { Box, Stack, Typography } from '@mui/material'
import { formatCents } from '../../utils/money'
import { fg } from '../landing/landingTokens'

export function AmountLeft({ label, cents }: { label: string; cents: number }) {
  return (
    <Stack direction="row" justifyContent="space-between" alignItems="baseline">
      <Typography sx={{ fontSize: 15 }}>{label}</Typography>
      <Typography sx={{ fontSize: 15 }}>
        <b>{formatCents(cents)}</b> <Box component="span" sx={{ color: fg.muted }}>left</Box>
      </Typography>
    </Stack>
  )
}
