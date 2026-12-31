import type { ReactNode } from 'react'
import { Typography } from '@mui/material'
import { fg } from '../landing/landingTokens'

export function SmallPrint({ children, mt = 0 }: { children: ReactNode; mt?: number }) {
  return <Typography sx={{ fontSize: 14, color: fg.muted, lineHeight: 1.55, mt }}>{children}</Typography>
}
