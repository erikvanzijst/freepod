import { Link as RouterLink } from 'react-router-dom'
import { Alert, Box, Card, Chip, CircularProgress, Stack, Typography } from '@mui/material'
import ChevronRightRounded from '@mui/icons-material/ChevronRightRounded'
import { useAuth } from '../../state/AuthContext'
import AppIcon from '../apppage/AppIcon'
import { fg, line } from '../landing/landingTokens'
import { deploymentView } from '../deployment/deploymentView'
import { appCount, grantSummary, keyCount } from './grantText'
import { useApiAccess, type DelegateInfo } from './useApiAccess'

function DelegateRow({ delegate }: { delegate: DelegateInfo }) {
  const { deployment, selection, keys } = delegate
  const view = deploymentView(deployment)
  const product = deployment.desired_template?.product?.name
  return (
    <Box
      component={RouterLink}
      to={`/settings/api-access/${deployment.id}`}
      sx={{
        display: 'flex',
        alignItems: 'center',
        flexWrap: 'wrap',
        gap: 2,
        p: 2,
        borderRadius: '12px',
        border: `1px solid ${line.soft}`,
        background: 'rgba(255,255,255,0.03)',
        color: 'inherit',
        textDecoration: 'none',
        transition: 'border-color 0.15s, background 0.15s',
        '&:hover': { borderColor: 'rgba(137,169,255,0.45)', background: 'rgba(255,255,255,0.05)' },
      }}
    >
      <AppIcon name={view.appName} src={view.iconUrl} size={40} />
      <Box sx={{ flex: '1 1 220px', minWidth: 0 }}>
        <Typography noWrap sx={{ fontWeight: 600, fontSize: 16 }}>{view.appName}</Typography>
        <Typography noWrap sx={{ fontSize: 13.5, color: fg.muted }}>
          {[product, `added ${view.since}`].filter(Boolean).join(' · ')}
        </Typography>
      </Box>
      <Typography sx={{ flex: '1 1 200px', fontSize: 13.5, color: fg.muted }}>{grantSummary(deployment.api_scopes)}</Typography>
      <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
        <Chip size="small" label={appCount(selection.length)} color={selection.length ? 'primary' : 'default'} variant="outlined" />
        {keys.length > 0 && <Chip size="small" label={keyCount(keys.length)} variant="outlined" />}
      </Stack>
      <ChevronRightRounded sx={{ color: fg.faint }} />
    </Box>
  )
}

/** Settings › API access: every deployment that acts on the owner's behalf. */
export function ApiAccessPanel() {
  const { user } = useAuth()
  const { delegates, isLoading, isError } = useApiAccess(user?.id)

  return (
    <Card sx={{ p: { xs: 2.5, sm: 3 } }}>
      <Typography variant="h6">API access</Typography>
      <Typography color="text.secondary" variant="body2" sx={{ mt: 0.5, mb: 2.5 }}>
        Apps and tokens that act on your behalf on Freepod. Each can do only what its permissions allow, and only to
        the apps it can see or control.
      </Typography>

      {isLoading && (
        <Stack alignItems="center" sx={{ py: 6 }}>
          <CircularProgress size={22} />
        </Stack>
      )}
      {isError && (
        <Alert severity="error" variant="outlined">
          Could not load what acts on your behalf.
        </Alert>
      )}
      {!isLoading && !isError && delegates.length > 0 && (
        <Stack spacing={1.25} sx={{ mb: 2 }}>
          {delegates.map((d) => (
            <DelegateRow key={d.deployment.id} delegate={d} />
          ))}
        </Stack>
      )}
      {!isLoading && !isError && (
        <Typography sx={{ fontSize: 13.5, color: fg.faint, lineHeight: 1.55, maxWidth: 680 }}>
          Some apps, like App Studio, need limited ability to act on your behalf and are granted this access
          automatically at installation. It ends when you delete the app. Here you see what each one can do and decide
          which of your apps it can see or control.
        </Typography>
      )}
    </Card>
  )
}

export default ApiAccessPanel
