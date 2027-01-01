import { Box, Button, Stack, Typography } from '@mui/material'
import type { DeploymentStorage } from '../../../api/types'
import { accent, fg, line } from '../../landing/landingTokens'
import { toneColor } from '../deploymentView'
import { STORAGE_NAMES, canRaise, fullExplanation, storageAmount, storageTone } from './storageView'

interface StorageGaugesProps {
  appName: string
  storage: DeploymentStorage[]
  running: boolean
  canEdit: boolean
  onChangeLimits: () => void
}

function StorageGauge({ storage }: { storage: DeploymentStorage }) {
  const tone = storageTone(storage)
  const name = STORAGE_NAMES[storage.kind]
  return (
    <Box sx={{ width: { xs: '100%', sm: 220 } }}>
      <Stack direction="row" justifyContent="space-between" spacing={1}>
        <Typography sx={{ fontSize: 14.5, whiteSpace: 'nowrap' }}>{name}</Typography>
        <Typography sx={{ fontSize: 14.5, color: fg.muted, whiteSpace: 'nowrap' }}>{storageAmount(storage)}</Typography>
      </Stack>
      {storage.percent !== null && (
        <Box
          role="meter"
          aria-label={name}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.min(storage.percent, 100)}
          sx={{ mt: 0.75, height: 6, borderRadius: '3px', background: line.soft, overflow: 'hidden' }}
        >
          <Box
            sx={{
              width: `${Math.min(storage.percent, 100)}%`,
              height: '100%',
              borderRadius: '3px',
              background: tone ? toneColor[tone] : accent.blue,
            }}
          />
        </Box>
      )}
    </Box>
  )
}

/** How full each kind of storage of an app is, and the way to its limits. */
export function StorageGauges({ appName, storage, running, canEdit, onChangeLimits }: StorageGaugesProps) {
  if (storage.length === 0) return null
  const explanation = fullExplanation(appName, storage, running)
  return (
    <Box component="section" aria-label="Storage">
      <Typography sx={{ fontSize: 12.5, color: fg.faint, mb: 0.75 }}>Storage</Typography>
      <Stack direction="row" flexWrap="wrap" useFlexGap alignItems="center" columnGap={4} rowGap={1.5}>
        {storage.map((s) => <StorageGauge key={s.kind} storage={s} />)}
        {explanation && <Typography sx={{ flexBasis: '100%', fontSize: 14, color: fg.muted }}>{explanation}</Typography>}
        {storage.some(canRaise) && (
          <Button variant="outlined" size="small" disabled={!canEdit} onClick={onChangeLimits}>Change limits</Button>
        )}
      </Stack>
    </Box>
  )
}
