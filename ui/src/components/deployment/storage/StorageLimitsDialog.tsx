import { useState } from 'react'
import {
  Alert,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogContentText,
  DialogTitle,
  InputAdornment,
  Stack,
  TextField,
} from '@mui/material'
import { useMutation } from '@tanstack/react-query'
import { ApiError } from '../../../api/client'
import { setStorageLimits } from '../../../api/endpoints'
import type { Deployment, StorageLimits } from '../../../api/types'
import { formatBytes } from '../../../utils/formatBytes'
import { useDeploymentUpdated } from '../useDeploymentUpdated'
import { changedLimits, limitError, limitText, type LimitDraft } from './limitDraft'
import { STORAGE_NAMES } from './storageView'

interface StorageLimitsDialogProps {
  deployment: Deployment
  onClose: () => void
}

function refusal(error: unknown): string {
  return error instanceof ApiError && error.status === 409
    ? 'This app is busy with another change. Try again shortly.'
    : "Couldn't change the limits. Try again shortly."
}

/** Raises how much an app may store. */
export function StorageLimitsDialog({ deployment, onClose }: StorageLimitsDialogProps) {
  const [draft, setDraft] = useState<LimitDraft>({})
  const onUpdated = useDeploymentUpdated(deployment.user_id)
  const save = useMutation({
    mutationFn: (limits: StorageLimits) => setStorageLimits(deployment.user_id, deployment.id, limits),
    onSuccess: (updated) => {
      void onUpdated(updated)
      onClose()
    },
  })
  const storage = deployment.storage ?? []
  const limits = changedLimits(storage, draft)
  const name = deployment.name
  const stopped = deployment.power.desired === 'stopped'

  return (
    <Dialog open onClose={onClose} maxWidth="xs" fullWidth>
      <form
        noValidate
        onSubmit={(event) => {
          event.preventDefault()
          if (limits && !save.isPending) save.mutate(limits)
        }}
      >
        <DialogTitle>Storage limits for {name}</DialogTitle>
        <DialogContent>
          <DialogContentText>
            Raising a limit gives {name} more room to grow and doesn't cost anything. We only charge for what you use.
          </DialogContentText>
          <Stack spacing={2.5} sx={{ my: 2.5 }}>
            {storage.map((s) => {
              const error = limitError(s, draft[s.kind])
              const used = s.used_bytes === null ? '' : `Uses ${formatBytes(s.used_bytes)} now. `
              return (
                <TextField
                  key={s.kind}
                  label={STORAGE_NAMES[s.kind]}
                  value={draft[s.kind] ?? limitText(s)}
                  onChange={(event) => setDraft((d) => ({ ...d, [s.kind]: event.target.value }))}
                  error={Boolean(error)}
                  helperText={error ?? `${used}You can go up to ${formatBytes(s.max_bytes)}.`}
                  slotProps={{
                    htmlInput: { inputMode: 'numeric' },
                    input: { endAdornment: <InputAdornment position="end">GB</InputAdornment> },
                  }}
                  fullWidth
                />
              )
            })}
          </Stack>
          <DialogContentText variant="body2">
            {stopped
              ? `The extra room is there when you start ${name}.`
              : `${name} keeps running. The extra room is there in a minute or two.`}{' '}
            You can't lower a limit afterwards.
          </DialogContentText>
          {save.error && <Alert severity="warning" sx={{ mt: 2 }}>{refusal(save.error)}</Alert>}
        </DialogContent>
        <DialogActions>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="contained" disabled={!limits || save.isPending}>Save</Button>
        </DialogActions>
      </form>
    </Dialog>
  )
}
