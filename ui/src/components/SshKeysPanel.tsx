import { useState } from 'react'
import { Link as RouterLink } from 'react-router-dom'
import {
  Alert,
  Box,
  Button,
  Card,
  CircularProgress,
  Divider,
  Link,
  Stack,
  Typography,
} from '@mui/material'
import AddRoundedIcon from '@mui/icons-material/AddRounded'
import VpnKeyOutlinedIcon from '@mui/icons-material/VpnKeyOutlined'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { addSshKey, listSshKeys } from '../api/endpoints'
import type { SshKey } from '../api/types'
import { useAuth } from '../state/AuthContext'
import { AddSshKeyDialog } from './AddSshKeyDialog'
import { accent, fg, line } from './landing/landingTokens'
import AppIcon from './apppage/AppIcon'
import { KeyRow } from './sshkeys/SshKeyRow'
import { useSshKeyRemoval } from './sshkeys/useSshKeyRemoval'
import { appCount } from './apiaccess/grantText'
import { useApiAccess, type DelegateInfo } from './apiaccess/useApiAccess'
import { deploymentView } from './deployment/deploymentView'

function EmptyState({ onAdd }: { onAdd: () => void }) {
  return (
    <Box sx={{ py: 5, textAlign: 'center' }}>
      <Box
        sx={{
          width: 52,
          height: 52,
          mx: 'auto',
          mb: 2,
          borderRadius: '50%',
          display: 'grid',
          placeItems: 'center',
          color: accent.cyan,
          border: `1px solid ${line.soft}`,
          background: 'rgba(56,189,248,0.06)',
        }}
      >
        <VpnKeyOutlinedIcon />
      </Box>
      <Typography variant="h6" sx={{ mb: 0.5 }}>
        No SSH keys yet
      </Typography>
      <Typography color="text.secondary" sx={{ maxWidth: 460, mx: 'auto', mb: 2.5 }}>
        An SSH key identifies you to the platform without a password. Paste a public
        key you already have, or run <code>freepod key add</code> to create one and
        register it in a single step.
      </Typography>
      <Button variant="contained" startIcon={<AddRoundedIcon />} onClick={onAdd}>
        Add SSH key
      </Button>
    </Box>
  )
}

function KeyList({ keys, onDelete }: { keys: SshKey[]; onDelete: (key: SshKey) => void }) {
  return (
    <>
      {keys.map((item, index) => (
        <Box key={item.fingerprint}>
          {index > 0 && <Divider />}
          <KeyRow item={item} onDelete={onDelete} />
        </Box>
      ))}
    </>
  )
}

function GroupHeading({ title, subtitle }: { title: string; subtitle: string }) {
  return (
    <Box sx={{ mt: 3, mb: 0.5 }}>
      <Typography sx={{ fontWeight: 600, fontSize: 16 }}>{title}</Typography>
      <Typography color="text.secondary" variant="body2">{subtitle}</Typography>
    </Box>
  )
}

/** One delegate's keys, headed by the delegate; `delegate` is absent for a key whose delegate is gone (D9). */
function DelegateKeys({
  name,
  delegate,
  keys,
  onDelete,
}: {
  name: string
  delegate: DelegateInfo | undefined
  keys: SshKey[]
  onDelete: (key: SshKey) => void
}) {
  const view = delegate && deploymentView(delegate.deployment)
  return (
    <Box sx={{ mt: 1.5 }} data-testid="delegate-key-group">
      <Stack
        direction="row"
        alignItems="center"
        spacing={1.25}
        sx={{ py: 1, px: 1.25, borderRadius: '10px', border: `1px solid ${line.soft}`, background: 'rgba(255,255,255,0.02)' }}
      >
        {view && <AppIcon name={view.appName} src={view.iconUrl} size={24} />}
        <Typography sx={{ fontWeight: 600, fontSize: 14, flex: 1, minWidth: 0 }} noWrap>
          {view ? view.appName : name}
          {delegate && (
            <Box component="span" sx={{ color: fg.muted, fontWeight: 400 }}> · {appCount(delegate.selection.length)}</Box>
          )}
        </Typography>
        {delegate && (
          <Link component={RouterLink} to={`/settings/api-access/${delegate.deployment.id}`} sx={{ fontSize: 14, flexShrink: 0 }}>
            View in API access
          </Link>
        )}
      </Stack>
      <KeyList keys={keys} onDelete={onDelete} />
    </Box>
  )
}

/**
 * Manages the account's SSH public keys: the owner's own, and those each app
 * with API access added, grouped under it (D9).
 */
export function SshKeysPanel() {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const [addOpen, setAddOpen] = useState(false)
  const removal = useSshKeyRemoval(user?.id)
  const { delegates } = useApiAccess(user?.id)

  const keysQuery = useQuery({
    queryKey: ['ssh-keys', user?.id],
    queryFn: () => listSshKeys(user!.id),
    enabled: Boolean(user?.id),
  })

  const addMutation = useMutation({
    mutationFn: (payload: { public_key: string; label?: string }) =>
      addSshKey(user!.id, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['ssh-keys'] })
      setAddOpen(false)
    },
  })

  const keys = keysQuery.data ?? []
  const own = keys.filter((k) => k.delegate === null)
  const groups = new Map<string, SshKey[]>()
  for (const k of keys) {
    if (k.delegate !== null) groups.set(k.delegate, [...(groups.get(k.delegate) ?? []), k])
  }
  const delegateFor = (name: string) => delegates.find((d) => `deployment:${d.deployment.id}` === name)

  return (
    <Card sx={{ p: { xs: 2.5, sm: 3 } }}>
      <Stack
        direction={{ xs: 'column', sm: 'row' }}
        spacing={2}
        alignItems={{ xs: 'flex-start', sm: 'center' }}
        sx={{ mb: 1 }}
      >
        <Box sx={{ flex: 1 }}>
          <Typography variant="h6">SSH keys</Typography>
          <Typography color="text.secondary" variant="body2" sx={{ mt: 0.5 }}>
            Public keys that identify you to the platform. They belong to your
            account and apply to every app you own.
          </Typography>
        </Box>
        {keys.length > 0 && (
          <Button
            variant="contained"
            startIcon={<AddRoundedIcon />}
            onClick={() => setAddOpen(true)}
            sx={{ flexShrink: 0 }}
          >
            Add key
          </Button>
        )}
      </Stack>

      {keysQuery.isLoading && (
        <Stack alignItems="center" sx={{ py: 6 }}>
          <CircularProgress size={22} />
        </Stack>
      )}

      {keysQuery.error != null && (
        <Alert severity="error" variant="outlined" sx={{ mt: 2 }}>
          Could not load your SSH keys.
        </Alert>
      )}

      {!keysQuery.isLoading && keysQuery.error == null && (
        keys.length === 0 ? (
          <EmptyState onAdd={() => setAddOpen(true)} />
        ) : (
          <Box sx={{ mt: 1 }}>
            {own.length > 0 && (
              <>
                <GroupHeading title="Your keys" subtitle="Each opens all of your apps." />
                <KeyList keys={own} onDelete={removal.request} />
              </>
            )}
            {groups.size > 0 && (
              <>
                <GroupHeading
                  title="Added by apps with API access"
                  subtitle="Each only grants access to the apps that app can see or control."
                />
                {[...groups].map(([name, group]) => (
                  <DelegateKeys key={name} name={name} delegate={delegateFor(name)} keys={group} onDelete={removal.request} />
                ))}
              </>
            )}
          </Box>
        )
      )}

      <AddSshKeyDialog
        open={addOpen}
        pending={addMutation.isPending}
        error={addMutation.error}
        onAdd={(payload) => addMutation.mutate(payload)}
        onClose={() => {
          addMutation.reset()
          setAddOpen(false)
        }}
      />

      {removal.dialog}
    </Card>
  )
}

export default SshKeysPanel
