import { Box, Link, Stack, Typography } from '@mui/material'
import { Link as RouterLink } from 'react-router-dom'
import type { BillLine } from '../../api/types'
import { formatCents } from '../../utils/money'
import { fg, line as border } from '../landing/landingTokens'

interface BillLinesProps {
  lines: BillLine[]
  total: { label: string; cents: number }
  /**
   * The apps that still exist, whose names link to the dashboard; the others are
   * marked as deleted. Undefined while that isn't known.
   */
  existing: Set<string> | undefined
}

/** The lines of a bill, or of a month under way, and what they add up to. */
export function BillLines({ lines, total, existing }: BillLinesProps) {
  return (
    <Box>
      <Box component="ul" aria-label="Lines" sx={{ m: 0, p: 0, listStyle: 'none' }}>
        {lines.map((line) => (
          <Row
            key={line.deployment_id ?? line.description}
            line={line}
            exists={line.deployment_id != null ? existing?.has(line.deployment_id) : undefined}
          />
        ))}
      </Box>
      <Stack
        direction="row"
        justifyContent="space-between"
        sx={{ borderTop: `1px solid ${border.soft}`, mt: 0.75, pt: 1.65, pb: 0.9 }}
      >
        <Typography sx={{ fontSize: 15, fontWeight: 600 }}>{total.label}</Typography>
        <Amount cents={total.cents} strong />
      </Stack>
    </Box>
  )
}

/** `exists` is undefined on a line that isn't an app's, or while it isn't known. */
function Row({ line, exists }: { line: BillLine; exists: boolean | undefined }) {
  const color = line.net_cents < 0 ? fg.muted : fg.primary
  return (
    <Stack component="li" direction="row" justifyContent="space-between" spacing={2} sx={{ py: 0.9 }}>
      <Stack direction={{ xs: 'column', sm: 'row' }} alignItems="baseline" spacing={{ xs: 0, sm: 1.25 }} sx={{ minWidth: 0 }}>
        {exists ? (
          <Link
            component={RouterLink}
            to={`/?search=${encodeURIComponent(line.hostname ?? line.description)}`}
            noWrap
            sx={{ fontSize: 15, color: 'primary.light', maxWidth: 1 }}
          >
            {line.description}
          </Link>
        ) : (
          <Box sx={{ display: 'flex', maxWidth: 1, minWidth: 0, whiteSpace: 'pre' }}>
            <Typography noWrap sx={{ fontSize: 15, color }}>{line.description}</Typography>
            {exists === false && <Typography sx={{ fontSize: 15, color: fg.faint }}> (deleted)</Typography>}
          </Box>
        )}
        {line.hostname && (
          <Typography noWrap sx={{ fontSize: 13.5, color: fg.faint, maxWidth: 1 }}>{line.hostname}</Typography>
        )}
      </Stack>
      <Amount cents={line.net_cents} color={color} />
    </Stack>
  )
}

function Amount({ cents, strong, color }: { cents: number; strong?: boolean; color?: string }) {
  return (
    <Typography sx={{ fontSize: 15, fontWeight: strong ? 600 : 400, color, fontVariantNumeric: 'tabular-nums', whiteSpace: 'nowrap' }}>
      {formatCents(cents)}
    </Typography>
  )
}
