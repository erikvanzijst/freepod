import { useState } from 'react'
import {
  Alert,
  Box,
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  Stack,
  Typography,
} from '@mui/material'
import PeopleOutlineRounded from '@mui/icons-material/PeopleOutlineRounded'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { addToSelection } from '../../api/endpoints'
import { ApiError } from '../../api/client'
import type { Deployment } from '../../api/types'
import AppIcon from '../apppage/AppIcon'
import { SearchField } from '../appsgallery/GalleryParts'
import { accent, fg, line } from '../landing/landingTokens'
import { deploymentView } from '../deployment/deploymentView'
import { grantConsequences } from './grantText'
import type { DelegateInfo } from './useApiAccess'
import { sharedWith } from './shared'

interface AddAppDialogProps {
  userId: number
  delegate: DelegateInfo
  /** The owner's deployments, from the listing. */
  deployments: Deployment[]
  /** `?add=<name, hostname or id>`: preselected when offered, otherwise searched for (D6). */
  initialApp?: string
  onClose: () => void
}

function offeredApps(delegate: DelegateInfo, deployments: Deployment[]): Deployment[] {
  const selected = new Set(delegate.selection)
  return deployments.filter(
    (d) =>
      d.id !== delegate.deployment.id &&
      !selected.has(d.id) &&
      d.status !== 'deleting' &&
      d.status !== 'deleted',
  )
}

function identifies(d: Deployment, value: string): boolean {
  const v = value.trim().toLowerCase()
  return [d.id, d.hostname, d.name].some((field) => field?.toLowerCase() === v)
}

function detail(d: Deployment): string {
  return [d.desired_template?.product?.name, d.hostname].filter(Boolean).join(' · ')
}

function matches(d: Deployment, query: string): boolean {
  const q = query.trim().toLowerCase()
  return !q || d.name.toLowerCase().includes(q) || (d.hostname ?? '').toLowerCase().includes(q)
}

/** Hands one of the owner's apps to a delegate: a picker, then what granting it means. */
export function AddAppDialog({ userId, delegate, deployments, initialApp, onClose }: AddAppDialogProps) {
  const queryClient = useQueryClient()
  const delegateName = deploymentView(delegate.deployment).appName
  const offered = offeredApps(delegate, deployments)
  const preselected = initialApp ? offered.find((d) => identifies(d, initialApp)) : undefined
  const [query, setQuery] = useState(preselected || !initialApp ? '' : initialApp)
  const [chosenId, setChosenId] = useState<string | null>(preselected?.id ?? null)
  const [step, setStep] = useState<'pick' | 'confirm'>('pick')

  const shown = offered.filter((d) => matches(d, query))
  const chosen = shown.find((d) => d.id === chosenId)
  const scopes = delegate.deployment.api_scopes
  const writes = scopes.includes('deployments:write')
  const shared = sharedWith(delegate.deployment)

  const grant = useMutation({
    mutationFn: (deploymentId: string) => addToSelection(userId, delegate.deployment.id, deploymentId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['delegations'] })
      onClose()
    },
  })

  const title = `Grant ${delegateName} access to an app`

  if (step === 'confirm' && chosen) {
    const verb = writes ? 'manage' : 'see'
    const bullets = grantConsequences(scopes, chosen.name, delegateName)
    const failure =
      grant.error instanceof ApiError && grant.error.status === 404
        ? `${chosen.name} can no longer be added. It may have been deleted in the meantime.`
        : grant.error
          ? `${chosen.name} could not be added. Try again.`
          : null
    return (
      <Dialog open onClose={onClose} maxWidth="sm" fullWidth aria-label={title}>
        <DialogTitle>
          Let {delegateName} {verb} {chosen.name}?
        </DialogTitle>
        <DialogContent>
          {bullets.length > 0 ? (
            <>
              <Typography sx={{ color: fg.muted, mb: 1 }}>{delegateName} will be able to:</Typography>
              <Box component="ul" sx={{ m: 0, pl: 2.5, display: 'flex', flexDirection: 'column', gap: 0.75, lineHeight: 1.5 }}>
                {bullets.map((b) => (
                  <li key={b}>{b}</li>
                ))}
              </Box>
            </>
          ) : (
            <Typography sx={{ color: fg.muted }}>
              {delegateName}'s permissions give it no access to apps, so it will not be able to do anything with{' '}
              {chosen.name}.
            </Typography>
          )}
          {shared > 0 && (
            <Alert severity="warning" icon={<PeopleOutlineRounded />} sx={{ mt: 2 }}>
              So will the {shared} {shared === 1 ? 'person' : 'people'} you shared {delegateName} with.
            </Alert>
          )}
          <Typography sx={{ mt: 2, fontSize: 13.5, color: fg.faint }}>
            You can remove it again at any time on {delegateName}'s page.
          </Typography>
          {failure && (
            <Alert severity="error" variant="outlined" sx={{ mt: 2 }}>
              {failure}
            </Alert>
          )}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => { grant.reset(); setStep('pick') }}>Back</Button>
          <Button variant="contained" disabled={grant.isPending} onClick={() => grant.mutate(chosen.id)}>
            Let {delegateName} {verb} {chosen.name}
          </Button>
        </DialogActions>
      </Dialog>
    )
  }

  return (
    <Dialog open onClose={onClose} maxWidth="sm" fullWidth aria-label={title}>
      <DialogTitle>{title}</DialogTitle>
      <DialogContent>
        <Typography sx={{ color: fg.muted, mb: 2 }}>Choose one of your apps for {delegateName} to manage.</Typography>
        <SearchField value={query} onChange={setQuery} fullWidth placeholder="Search your apps by name or address" />
        <Stack spacing={0.75} sx={{ mt: 1.5, maxHeight: 320, overflow: 'auto' }} role="listbox" aria-label="Your apps">
          {shown.map((d) => {
            const view = deploymentView(d)
            const selected = d.id === chosenId
            return (
              <Box
                key={d.id}
                component="button"
                type="button"
                role="option"
                aria-selected={selected}
                onClick={() => setChosenId(d.id)}
                sx={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 1.5,
                  p: 1.25,
                  borderRadius: '10px',
                  border: `1px solid ${selected ? accent.blue : line.soft}`,
                  background: selected ? 'rgba(91,140,255,0.12)' : 'transparent',
                  color: 'inherit',
                  font: 'inherit',
                  textAlign: 'left',
                  cursor: 'pointer',
                }}
              >
                <AppIcon name={view.appName} src={view.iconUrl} size={32} />
                <Box sx={{ flex: 1, minWidth: 0 }}>
                  <Typography noWrap sx={{ fontWeight: 600 }} data-testid="app-name">{d.name}</Typography>
                  <Typography noWrap sx={{ fontSize: 13, color: fg.muted }}>{detail(d)}</Typography>
                </Box>
                {selected && <Typography sx={{ fontSize: 13, color: accent.blue }}>Selected</Typography>}
              </Box>
            )
          })}
          {shown.length === 0 && (
            <Typography sx={{ p: 1.5, fontSize: 14, color: fg.muted }}>
              None of your other apps match. Apps {delegateName} can already see or control aren't listed.
            </Typography>
          )}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="contained" disabled={!chosen} onClick={() => setStep('confirm')}>
          Continue
        </Button>
      </DialogActions>
    </Dialog>
  )
}

export default AddAppDialog
