import { useEffect, useState, type ReactNode } from 'react'
import { Link as RouterLink, useParams, useSearchParams } from 'react-router-dom'
import {
  Alert,
  Box,
  Breadcrumbs,
  Button,
  Card,
  CircularProgress,
  Divider,
  Link,
  Stack,
  Typography,
} from '@mui/material'
import AddRoundedIcon from '@mui/icons-material/AddRounded'
import PeopleOutlineRounded from '@mui/icons-material/PeopleOutlineRounded'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { addToSelection, removeFromSelection } from '../../api/endpoints'
import type { Deployment } from '../../api/types'
import { useAuth } from '../../state/AuthContext'
import AppIcon from '../apppage/AppIcon'
import { AccessDialog } from '../access/AccessDialog'
import { fg, line, MONO } from '../landing/landingTokens'
import { deploymentView } from '../deployment/deploymentView'
import { OpenButton, StatusLine } from '../deployment/DeploymentParts'
import { KeyRow } from '../sshkeys/SshKeyRow'
import { useSshKeyRemoval } from '../sshkeys/useSshKeyRemoval'
import { AddAppDialog } from './AddAppDialog'
import { grantAreas, verbatimScopes } from './grantText'
import { sharedWith } from './shared'
import { useApiAccess, type DelegateInfo } from './useApiAccess'

function Section({ title, subtitle, action, children }: { title: string; subtitle?: string; action?: ReactNode; children: ReactNode }) {
  return (
    <Box sx={{ border: `1px solid ${line.soft}`, borderRadius: '12px', background: 'rgba(255,255,255,0.03)' }}>
      <Stack direction="row" spacing={2} alignItems="flex-start" flexWrap="wrap" useFlexGap sx={{ px: 2.25, pt: 2, pb: 1 }}>
        <Box sx={{ flex: '1 1 280px' }}>
          <Typography component="h3" sx={{ fontWeight: 600, fontSize: 17 }}>{title}</Typography>
          {subtitle && <Typography sx={{ fontSize: 14, color: fg.muted, mt: 0.5, lineHeight: 1.5 }}>{subtitle}</Typography>}
        </Box>
        {action}
      </Stack>
      {children}
    </Box>
  )
}

function Grant({ deployment }: { deployment: Deployment }) {
  const product = deployment.desired_template?.product?.name
  return (
    <Section title="What it can do" subtitle={product ? `Set by the ${product} product.` : undefined}>
      <Box sx={{ px: 2.25, pb: 1.5 }}>
        {grantAreas(deployment.api_scopes).map((a) => (
          <Stack
            key={a.area}
            direction="row"
            spacing={2}
            flexWrap="wrap"
            useFlexGap
            sx={{ py: 1.5, borderBottom: `1px solid ${line.soft}` }}
          >
            <Typography sx={{ width: 120, fontWeight: 600 }}>{a.area}</Typography>
            <Typography sx={{ flex: '1 1 300px', color: a.level === 'none' ? fg.muted : 'text.primary', lineHeight: 1.5 }}>
              {a.description}
            </Typography>
            <Typography
              sx={{ alignSelf: 'flex-start', fontSize: 13, px: 1.25, py: 0.25, borderRadius: 999, color: a.level === 'none' ? fg.muted : '#B7CBFF', background: a.level === 'none' ? 'rgba(148,163,184,0.12)' : 'rgba(91,140,255,0.14)' }}
            >
              {a.label}
            </Typography>
          </Stack>
        ))}
        <Typography sx={{ fontFamily: MONO, fontSize: 12, color: fg.faint, pt: 1 }} data-testid="verbatim-scopes">
          {verbatimScopes(deployment.api_scopes)}
        </Typography>
      </Box>
    </Section>
  )
}

/** The rows on screen: the selection, plus rows removed on this page kept in place until it is left (D5). */
function useStableOrder(selection: string[], removed: ReadonlySet<string>): string[] {
  const [order, setOrder] = useState<string[]>(selection)
  const kept = order.filter((id) => selection.includes(id) || removed.has(id))
  const next = [...kept, ...selection.filter((id) => !kept.includes(id))]
  if (next.length !== order.length || next.some((id, i) => id !== order[i])) setOrder(next)
  return next
}

function Apps({ userId, delegate, byId, onAdd }: { userId: number; delegate: DelegateInfo; byId: Map<string, Deployment>; onAdd: () => void }) {
  const queryClient = useQueryClient()
  const name = deploymentView(delegate.deployment).appName
  const [removed, setRemoved] = useState<ReadonlySet<string>>(new Set())
  const [failure, setFailure] = useState<string | null>(null)
  const order = useStableOrder(delegate.selection, removed)

  const refresh = () => queryClient.invalidateQueries({ queryKey: ['delegations'] })
  const remove = useMutation({
    mutationFn: (id: string) => removeFromSelection(userId, delegate.deployment.id, id),
    onSuccess: (_, id) => {
      setRemoved((prev) => new Set(prev).add(id))
      setFailure(null)
      void refresh()
    },
    onError: (_, id) => setFailure(`${byId.get(id)?.name ?? 'The app'} could not be removed. Try again.`),
  })
  const undo = useMutation({
    mutationFn: (id: string) => addToSelection(userId, delegate.deployment.id, id),
    onSuccess: async (_, id) => {
      await refresh()
      setRemoved((prev) => {
        const next = new Set(prev)
        next.delete(id)
        return next
      })
      setFailure(null)
    },
    onError: (_, id) => setFailure(`${byId.get(id)?.name ?? 'The app'} could not be added back. It may have been deleted.`),
  })
  const busy = remove.isPending || undo.isPending

  return (
    <Section
      title="Apps it can see or control"
      subtitle="Apps it builds are added on their own. Your other apps don't exist for it."
      action={
        <Button variant="contained" startIcon={<AddRoundedIcon />} onClick={onAdd} sx={{ flexShrink: 0 }}>
          Add an app
        </Button>
      }
    >
      <Box sx={{ px: 2.25, pb: 1 }}>
        {order.length === 0 && <Typography sx={{ py: 1.5, color: fg.muted, fontSize: 14 }}>No apps yet.</Typography>}
        {order.map((id) => {
          const d = byId.get(id)
          if (!d) return null
          const view = deploymentView(d)
          const gone = removed.has(id)
          return (
            <Stack
              key={id}
              direction="row"
              alignItems="center"
              spacing={1.75}
              sx={{ py: 1.5, borderTop: `1px solid ${line.soft}`, opacity: gone ? 0.45 : 1 }}
              data-testid="selected-app"
            >
              <AppIcon name={view.appName} src={view.iconUrl} size={34} />
              <Box sx={{ flex: 1, minWidth: 0 }}>
                <Typography noWrap sx={{ fontWeight: 600 }}>{d.name}</Typography>
                <Typography noWrap sx={{ fontSize: 13.5, color: fg.muted }}>
                  {[d.desired_template?.product?.name, d.hostname].filter(Boolean).join(' · ')}
                </Typography>
                {view.status.tone !== 'ok' && <StatusLine view={view} size={13} />}
              </Box>
              {gone ? (
                <Button variant="outlined" size="small" disabled={busy} onClick={() => undo.mutate(id)}>
                  Undo
                </Button>
              ) : (
                <Button variant="outlined" size="small" disabled={busy} onClick={() => remove.mutate(id)} aria-label={`Remove ${d.name} from ${name}`}>
                  Remove
                </Button>
              )}
            </Stack>
          )
        })}
        {failure && (
          <Alert severity="error" variant="outlined" sx={{ mb: 1 }}>
            {failure}
          </Alert>
        )}
      </Box>
      <Divider />
      <Typography sx={{ px: 2.25, py: 1.5, fontSize: 13.5, color: fg.faint }}>
        Removing an app only takes {name}'s access away. The app keeps running.
      </Typography>
    </Section>
  )
}

function Keys({ userId, delegate }: { userId: number; delegate: DelegateInfo }) {
  const name = deploymentView(delegate.deployment).appName
  const removal = useSshKeyRemoval(userId)
  return (
    <Section
      title="SSH keys it added"
      subtitle={`They only grant access to the apps above, and are deleted automatically when ${name} is deleted.`}
    >
      <Box sx={{ px: 2.25, pb: 1 }}>
        {delegate.keys.length === 0 && (
          <Typography sx={{ py: 1.5, color: fg.muted, fontSize: 14 }}>{name} hasn't added any SSH keys.</Typography>
        )}
        {delegate.keys.map((k, i) => (
          <Box key={k.fingerprint}>
            {i > 0 && <Divider />}
            <KeyRow item={k} onDelete={removal.request} />
          </Box>
        ))}
      </Box>
      {removal.dialog}
    </Section>
  )
}

function NotFound() {
  return (
    <Card sx={{ p: { xs: 2.5, sm: 3 } }}>
      <Typography variant="h6">Nothing to show here</Typography>
      <Typography color="text.secondary" variant="body2" sx={{ mt: 0.5, mb: 2 }}>
        This app doesn't act on your behalf, or it no longer exists.
      </Typography>
      <Button component={RouterLink} to="/settings/api-access" variant="outlined">
        Back to API access
      </Button>
    </Card>
  )
}

/** One delegate's API access: what it can do, which apps it reaches, and the keys it added. */
export function DelegatePage() {
  const { user } = useAuth()
  const { deploymentId } = useParams()
  const [params, setParams] = useSearchParams()
  const [initialAdd] = useState(() => params.get('add'))
  const [adding, setAdding] = useState<{ app?: string } | null>(initialAdd !== null ? { app: initialAdd } : null)
  const [sharing, setSharing] = useState(false)
  const { byId, delegates, deployments, isLoading, isError } = useApiAccess(user?.id)
  const loaded = Boolean(user) && !isLoading

  useEffect(() => {
    if (!loaded || !params.has('add')) return
    const next = new URLSearchParams(params)
    next.delete('add')
    setParams(next, { replace: true })
  }, [loaded, params, setParams])

  if (isLoading || !user) {
    return (
      <Stack alignItems="center" sx={{ py: 6 }}>
        <CircularProgress size={22} />
      </Stack>
    )
  }
  if (isError) {
    return (
      <Alert severity="error" variant="outlined">
        Could not load this app's API access.
      </Alert>
    )
  }
  const delegate = delegates.find((d) => d.deployment.id === deploymentId)
  if (!delegate) return <NotFound />

  const { deployment } = delegate
  const view = deploymentView(deployment)
  const product = deployment.desired_template?.product?.name
  const shared = sharedWith(deployment)

  return (
    <Stack spacing={2.75}>
      <Breadcrumbs aria-label="Breadcrumb">
        <Link component={RouterLink} to="/settings/api-access" underline="hover">
          API access
        </Link>
        <Typography color="text.primary">{view.appName}</Typography>
      </Breadcrumbs>

      <Stack direction="row" alignItems="center" spacing={2} flexWrap="wrap" useFlexGap>
        <AppIcon name={view.appName} src={view.iconUrl} size={52} />
        <Box sx={{ flex: '1 1 260px', minWidth: 0 }}>
          <Typography variant="h5" component="h2" sx={{ fontWeight: 600 }}>{view.appName}</Typography>
          <Typography sx={{ fontSize: 14, color: fg.muted, mt: 0.5 }}>
            {[product, view.address, `added ${view.since}`].filter(Boolean).join(' · ')}
          </Typography>
        </Box>
        <OpenButton view={view} label="Open app" />
      </Stack>

      {shared > 0 && (
        <Alert severity="warning" icon={<PeopleOutlineRounded />}>
          {view.appName} is shared with {shared} {shared === 1 ? 'other' : 'others'}, and everyone who can open it acts
          with this access.{' '}
          <Link component="button" type="button" onClick={() => setSharing(true)} sx={{ verticalAlign: 'baseline', color: 'inherit', fontWeight: 600 }}>
            Change who it's shared with
          </Link>
        </Alert>
      )}

      <Grant deployment={deployment} />
      <Apps userId={user.id} delegate={delegate} byId={byId} onAdd={() => setAdding({})} />
      <Keys userId={user.id} delegate={delegate} />

      <Typography sx={{ fontSize: 13.5, color: fg.faint }}>
        To disconnect {view.appName} altogether, delete it from your{' '}
        <Link component={RouterLink} to="/">dashboard</Link>.
      </Typography>

      {adding && (
        <AddAppDialog
          userId={user.id}
          delegate={delegate}
          deployments={deployments}
          initialApp={adding.app}
          onClose={() => setAdding(null)}
        />
      )}
      {sharing && (
        <AccessDialog
          userId={user.id}
          deploymentId={deployment.id}
          hostname={deployment.hostname}
          appName={view.appName}
          signOutBlocked={
            deployment.auth?.protocol === 'oidc' &&
            (deployment.power.desired === 'stopped' || deployment.power.applied === 'stopped')
          }
          onClose={() => setSharing(false)}
        />
      )}
    </Stack>
  )
}

export default DelegatePage
