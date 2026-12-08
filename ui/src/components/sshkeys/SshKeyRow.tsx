import { Box, Button, Chip, Stack, Typography } from '@mui/material'
import VpnKeyOutlinedIcon from '@mui/icons-material/VpnKeyOutlined'
import type { SshKey } from '../../api/types'
import { parseUtc } from '../../utils/formatDate'
import { CopyButton } from '../CopyButton'
import { accent, fg, line, MONO } from '../landing/landingTokens'

function formatAdded(iso: string): string {
  const date = parseUtc(iso)
  if (Number.isNaN(date.getTime())) return iso
  return date.toLocaleDateString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  })
}

/** `ssh-ed25519` → `Ed25519`; `sk-ecdsa-...` → `ECDSA (security key)`. */
function describeType(keyType: string, bits: number): string {
  const hardware = keyType.startsWith('sk-')
  const base = keyType.replace(/^sk-/, '').replace(/@openssh\.com$/, '')
  let name = base
  if (base.startsWith('ssh-ed25519')) name = 'Ed25519'
  else if (base.startsWith('ssh-rsa')) name = `RSA ${bits}`
  else if (base.startsWith('ecdsa')) name = `ECDSA ${bits}`
  return hardware ? `${name} · security key` : name
}

/** The scopes a key was added with, shown as given when they are not `*`. */
function KeyScopes({ scopes }: { scopes: string }) {
  if (scopes === '*') return null
  return (
    <Typography
      variant="caption"
      color="text.secondary"
      component="div"
      sx={{ fontFamily: MONO, overflowWrap: 'anywhere' }}
    >
      Scopes: {scopes}
    </Typography>
  )
}

export function KeyRow({ item, onDelete }: { item: SshKey; onDelete: (key: SshKey) => void }) {
  // An unlabeled key is named by its fingerprint rather than a placeholder:
  // the fingerprint is the identity, and inventing a label here would be the
  // same mistake the platform deliberately does not make.
  const titled = Boolean(item.label)
  return (
    <Stack
      direction="row"
      alignItems="center"
      flexWrap="wrap"
      columnGap={1.5}
      rowGap={1}
      sx={{
        py: 1.5,
        px: { xs: 0, sm: 0.5 },
        borderRadius: '12px',
        transition: 'background 0.15s',
        '&:hover': { background: 'rgba(255,255,255,0.02)' },
      }}
    >
      <Box
        sx={{
          width: 34,
          height: 34,
          flexShrink: 0,
          borderRadius: '50%',
          display: 'grid',
          placeItems: 'center',
          color: accent.cyan,
          border: `1px solid ${line.soft}`,
          background: 'rgba(56,189,248,0.08)',
        }}
      >
        <VpnKeyOutlinedIcon fontSize="small" />
      </Box>

      <Box sx={{ flex: '1 1 260px', minWidth: 0 }}>
        <Stack direction="row" spacing={1} alignItems="center" sx={{ mb: 0.25, minWidth: 0 }}>
          <Typography
            noWrap
            sx={
              titled
                ? { fontWeight: 600 }
                : { fontWeight: 600, fontFamily: MONO, fontSize: 13.5 }
            }
            title={titled ? undefined : item.fingerprint}
          >
            {titled ? item.label : item.fingerprint}
          </Typography>
          <Chip
            size="small"
            variant="outlined"
            label={describeType(item.key_type, item.bits)}
            sx={{ height: 20, fontSize: 11, color: fg.muted, flexShrink: 0 }}
          />
          {!titled && <CopyButton value={item.fingerprint} label="fingerprint" />}
        </Stack>
        {titled && (
          <Stack direction="row" alignItems="center" spacing={0.5} sx={{ minWidth: 0 }}>
            <Typography
              sx={{
                fontFamily: MONO,
                fontSize: 12.5,
                color: fg.muted,
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
              }}
              title={item.fingerprint}
            >
              {item.fingerprint}
            </Typography>
            <CopyButton value={item.fingerprint} label="fingerprint" />
          </Stack>
        )}
        <KeyScopes scopes={item.scopes} />
      </Box>

      <Stack direction="row" alignItems="center" spacing={2} sx={{ ml: 'auto', flexShrink: 0 }}>
        <Typography variant="body2" color="text.secondary" sx={{ whiteSpace: 'nowrap' }}>
          Added {formatAdded(item.created_at)}
        </Typography>
        <Button
          variant="outlined"
          size="small"
          aria-label={`Remove ${item.label ?? item.fingerprint}`}
          onClick={() => onDelete(item)}
        >
          Remove
        </Button>
      </Stack>
    </Stack>
  )
}
