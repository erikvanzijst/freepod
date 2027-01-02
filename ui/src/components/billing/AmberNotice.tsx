import type { ReactNode } from 'react'
import { Box, Stack, Typography } from '@mui/material'
import PauseCircleOutlineRounded from '@mui/icons-material/PauseCircleOutlineRounded'
import { fg } from '../landing/landingTokens'

const AMBER = '#FBBF24'

/** What is used up and what that means; its action moves below the text on a phone. */
export function AmberNotice({ title, children, action }: { title: string; children: ReactNode; action?: ReactNode }) {
  return (
    <Stack
      component="section"
      aria-label={title}
      direction={{ xs: 'column', sm: 'row' }}
      alignItems={{ xs: 'flex-start', sm: 'center' }}
      spacing={2}
      sx={{ px: 2.5, py: 2, borderRadius: '12px', background: `${AMBER}14`, border: `1px solid ${AMBER}40` }}
    >
      <Stack direction="row" spacing={1.5} sx={{ flex: 1, minWidth: 0 }}>
        <PauseCircleOutlineRounded sx={{ fontSize: 22, color: AMBER }} />
        <Box sx={{ minWidth: 0 }}>
          <Typography sx={{ fontWeight: 700, fontSize: 15.5 }}>{title}</Typography>
          <Typography sx={{ mt: 0.25, fontSize: 14, color: fg.muted, lineHeight: 1.55, overflowWrap: 'anywhere' }}>{children}</Typography>
        </Box>
      </Stack>
      {action && <Box sx={{ flex: '0 0 auto', pl: { xs: 4.5, sm: 0 } }}>{action}</Box>}
    </Stack>
  )
}
