import { Box, Collapse, Stack, Typography } from '@mui/material'
import ExpandMoreRounded from '@mui/icons-material/ExpandMoreRounded'
import type { Bill } from '../../api/types'
import { formatCents } from '../../utils/money'
import { fg, line } from '../landing/landingTokens'
import { BillLines } from './BillLines'
import { billedMonthAndYear } from './billingDates'

interface BillRowProps {
  bill: Bill
  open: boolean
  existing: Set<string> | undefined
  onToggle: () => void
}

/** A bill as a row that opens in place to its lines. */
export function BillRow({ bill, open, existing, onToggle }: BillRowProps) {
  return (
    <Box sx={{ borderTop: `1px solid ${line.soft}` }}>
      <Stack
        component="button"
        onClick={onToggle}
        aria-expanded={open}
        direction="row"
        alignItems="center"
        spacing={{ xs: 1, sm: 2 }}
        sx={{ width: 1, py: 1.75, px: 0, border: 0, background: 'none', color: 'inherit', font: 'inherit', textAlign: 'left', cursor: 'pointer' }}
      >
        <Stack
          direction={{ xs: 'column', sm: 'row' }}
          alignItems={{ sm: 'center' }}
          justifyContent="space-between"
          sx={{ flex: 1, minWidth: 0 }}
        >
          <Typography sx={{ fontSize: 15 }}>{billedMonthAndYear(bill.period_end)}</Typography>
          {bill.net_cents === 0 && <Typography sx={{ fontSize: 14, color: fg.faint, whiteSpace: 'nowrap' }}>Nothing to pay</Typography>}
        </Stack>
        <Typography sx={{ fontSize: 15, minWidth: 56, textAlign: 'right', fontVariantNumeric: 'tabular-nums' }}>
          {formatCents(bill.net_cents)}
        </Typography>
        <ExpandMoreRounded sx={{ color: fg.faint, transition: 'transform 0.2s', transform: open ? 'rotate(180deg)' : 'none' }} />
      </Stack>
      <Collapse in={open} unmountOnExit>
        <Box sx={{ pb: 2, pr: { xs: 0, sm: 5 } }}>
          <BillLines lines={bill.lines} total={{ label: 'To pay', cents: bill.net_cents }} existing={existing} />
        </Box>
      </Collapse>
    </Box>
  )
}
