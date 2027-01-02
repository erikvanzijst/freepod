import { useState } from 'react'
import { Link as RouterLink } from 'react-router-dom'
import { Alert, Box, Button, Collapse, LinearProgress, Stack, Typography } from '@mui/material'
import ExpandMoreRounded from '@mui/icons-material/ExpandMoreRounded'
import TuneRounded from '@mui/icons-material/TuneRounded'
import FolderOutlined from '@mui/icons-material/FolderOutlined'
import StorageOutlined from '@mui/icons-material/StorageOutlined'
import MenuBookRounded from '@mui/icons-material/MenuBookRounded'
import DeleteOutlineRounded from '@mui/icons-material/DeleteOutlineRounded'
import PeopleOutlineRounded from '@mui/icons-material/PeopleOutlineRounded'
import LockOutlined from '@mui/icons-material/LockOutlined'
import StopCircleOutlined from '@mui/icons-material/StopCircleOutlined'
import PlayCircleOutlined from '@mui/icons-material/PlayCircleOutlined'
import VerifiedUserOutlined from '@mui/icons-material/VerifiedUserOutlined'
import { fg, line } from '../landing/landingTokens'
import AppIcon from '../apppage/AppIcon'
import { CopyButton } from '../CopyButton'
import { deploymentView, powerPhase, toneColor } from './deploymentView'
import { ProblemNotice, StatusLine, OpenButton, type DeploymentCardProps } from './DeploymentParts'
import { useDeploymentAccess } from './useDeploymentAccess'
import { AccessDialog } from '../access/AccessDialog'
import { StorageGauges } from './storage/StorageGauges'
import { StorageLimitsDialog } from './storage/StorageLimitsDialog'
import { storageNotice } from './storage/storageView'
import { StopAppDialog } from './StopAppDialog'
import { useDeploymentPower } from './useDeploymentPower'
import { useAppCost } from '../billing/useAppCost'
import { formatCents } from '../../utils/money'

/** A deployment as a row like the catalog's; it expands in place to everything else about the app. */
export function DeploymentRow({ deployment, userId, deletePending, onEdit, onDelete }: DeploymentCardProps) {
  const view = deploymentView(deployment)
  const storage = storageNotice(deployment)
  const [open, setOpen] = useState(Boolean(view.problem || storage))
  const [accessOpen, setAccessOpen] = useState(false)
  const [changingLimits, setChangingLimits] = useState(false)
  const changeLimits = () => setChangingLimits(true)
  const access = useDeploymentAccess(userId, deployment, open, changeLimits)
  const power = useDeploymentPower(userId, deployment)
  const [confirmStop, setConfirmStop] = useState(false)

  const cents = useAppCost(userId, deployment.id)
  const cost = cents !== undefined && formatCents(cents)

  const facts = [
    { label: 'Cost this month', value: cost },
    { label: 'Version', value: view.version },
    { label: 'Added', value: view.since },
  ].filter((f) => f.value)

  return (
    <Box sx={{ position: 'relative', borderBottom: `1px solid ${line.soft}` }}>
      <Stack direction="row" alignItems="center" spacing={{ xs: 1.75, sm: 2.5 }} sx={{ py: 2, px: 1 }}>
        <Box
          component="button"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          sx={{ display: 'flex', alignItems: 'center', gap: { xs: 1.75, sm: 2.5 }, flex: 1, minWidth: 0, p: 0, border: 0, background: 'none', color: 'inherit', font: 'inherit', textAlign: 'left', cursor: 'pointer' }}
        >
          <AppIcon name={view.appName} src={view.iconUrl} size={48} />
          <Box sx={{ minWidth: 0, flex: 1 }}>
            <Stack
              direction={{ xs: 'column', sm: 'row' }}
              alignItems={{ xs: 'flex-start', sm: 'center' }}
              spacing={{ xs: 0.25, sm: 1.5 }}
              sx={{ minWidth: 0 }}
            >
              <Typography noWrap sx={{ fontWeight: 600, fontSize: 17 }}>{view.appName}</Typography>
              <StatusLine view={view} size={13.5} />
              {storage && (
                <Typography noWrap sx={{ fontSize: 13.5, fontWeight: 500, color: toneColor[storage.tone] }}>{storage.label}</Typography>
              )}
              {view.listed && view.signIn && (
                <Stack direction="row" alignItems="center" spacing={0.5} sx={{ color: fg.faint }} data-testid="sign-in-summary">
                  <LockOutlined sx={{ fontSize: 14 }} />
                  <Typography noWrap sx={{ fontSize: 13.5 }}>{view.signIn}</Typography>
                </Stack>
              )}
            </Stack>
            <Typography noWrap sx={{ fontSize: 14, color: fg.faint }}>{view.address}</Typography>
            {cost && <Typography sx={{ display: { md: 'none' }, fontSize: 14, color: fg.muted }}>{cost} this month</Typography>}
          </Box>
          <Box sx={{ display: { xs: 'none', md: 'block' }, textAlign: 'right' }}>
            {cost && <Typography sx={{ fontSize: 14, whiteSpace: 'nowrap' }}>{cost} this month</Typography>}
            {view.versionLabel && <Typography sx={{ fontSize: 13, color: fg.faint, whiteSpace: 'nowrap' }}>{view.versionLabel}</Typography>}
          </Box>
          <ExpandMoreRounded sx={{ color: fg.faint, transition: 'transform 0.2s', transform: open ? 'rotate(180deg)' : 'none' }} />
        </Box>
        <OpenButton view={view} />
      </Stack>
      {view.status.progress && <LinearProgress sx={{ position: 'absolute', left: 0, right: 0, bottom: -1, height: 2 }} />}

      <Collapse in={open} unmountOnExit>
        <Stack spacing={2.5} sx={{ pl: { xs: 1, sm: 10 }, pr: 1, pb: 3 }}>
          {view.status.hint && <Typography sx={{ fontSize: 14, color: fg.muted }}>{view.status.hint}</Typography>}
          {view.problem && <ProblemNotice problem={view.problem} />}
          {view.held && <ProblemNotice problem={view.held} tone="waiting" />}
          {power.error && <Alert severity="warning">{power.error}</Alert>}

          <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr 1fr', sm: 'repeat(6, auto)' }, justifyContent: 'start', columnGap: 5, rowGap: 2 }}>
            {view.address && (
              <Box sx={{ gridColumn: { xs: '1 / -1', sm: 'auto' } }}>
                <Typography sx={{ fontSize: 12.5, color: fg.faint }}>Address</Typography>
                <Stack direction="row" alignItems="center" spacing={0.25}>
                  <Typography sx={{ fontSize: 14.5 }}>{view.address}</Typography>
                  <CopyButton value={view.url!} label="address" />
                </Stack>
              </Box>
            )}
            {facts.map((f) => (
              <Box key={f.label}>
                <Typography sx={{ fontSize: 12.5, color: fg.faint }}>{f.label}</Typography>
                <Typography sx={{ fontSize: 14.5, lineHeight: '34px' }}>{f.value}</Typography>
              </Box>
            ))}
            {view.signIn && (
              <Box>
                <Typography sx={{ fontSize: 12.5, color: fg.faint }}>Who can sign in</Typography>
                <Stack direction="row" alignItems="center" spacing={0.75} sx={{ lineHeight: '34px' }}>
                  {view.listed && <LockOutlined sx={{ fontSize: 16, color: fg.muted }} />}
                  <Typography sx={{ fontSize: 14.5, lineHeight: '34px' }}>{view.signIn}</Typography>
                </Stack>
              </Box>
            )}
          </Box>

          <StorageGauges
            appName={view.appName}
            storage={deployment.storage ?? []}
            running={deployment.status === 'ready' && powerPhase(deployment) === 'running'}
            canEdit={view.canEdit}
            onChangeLimits={changeLimits}
          />

          <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
            {view.canEdit && (
              <Button variant="outlined" size="small" startIcon={<TuneRounded />} onClick={() => onEdit(deployment)}>Settings</Button>
            )}
            {view.listed && (
              <Button variant="outlined" size="small" startIcon={<PeopleOutlineRounded />} onClick={() => setAccessOpen(true)}>Share</Button>
            )}
            {deployment.api_scopes?.length > 0 && (
              <Button variant="outlined" size="small" startIcon={<VerifiedUserOutlined />} component={RouterLink} to={`/settings/api-access/${deployment.id}`}>
                API access
              </Button>
            )}
            {access.files && <Button variant="outlined" size="small" startIcon={<FolderOutlined />} onClick={access.files} title="Browse and download (read-only)">Files</Button>}
            {access.database && <Button variant="outlined" size="small" startIcon={<StorageOutlined />} onClick={access.database}>Database</Button>}
            {view.docsUrl && (
              <Button variant="outlined" size="small" startIcon={<MenuBookRounded />} href={view.docsUrl} target="_blank" rel="noreferrer">Docs</Button>
            )}
            <Box sx={{ flex: 1 }} />
            {view.canStop && (
              <Button size="small" startIcon={<StopCircleOutlined />} disabled={power.pending} onClick={() => setConfirmStop(true)}>
                Stop
              </Button>
            )}
            {view.canStart && (
              <Button size="small" startIcon={<PlayCircleOutlined />} disabled={power.pending} onClick={power.start}>
                Start
              </Button>
            )}
            {view.canRemove && (
              <Button size="small" startIcon={<DeleteOutlineRounded />} disabled={deletePending} onClick={() => onDelete(deployment)} sx={{ color: toneColor.problem }}>
                {deletePending ? 'Removing…' : 'Remove app'}
              </Button>
            )}
          </Stack>
        </Stack>
      </Collapse>
      {access.dialogs}
      {changingLimits && <StorageLimitsDialog deployment={deployment} onClose={() => setChangingLimits(false)} />}
      {confirmStop && (
        <StopAppDialog
          appName={view.appName}
          address={view.address}
          onCancel={() => setConfirmStop(false)}
          onConfirm={() => {
            setConfirmStop(false)
            power.stop()
          }}
        />
      )}
      {accessOpen && (
        <AccessDialog
          userId={userId}
          deploymentId={deployment.id}
          hostname={deployment.hostname}
          appName={view.appName}
          signOutBlocked={
            deployment.auth?.protocol === 'oidc' &&
            (deployment.power.desired === 'stopped' || deployment.power.applied === 'stopped')
          }
          onClose={() => setAccessOpen(false)}
        />
      )}
    </Box>
  )
}
