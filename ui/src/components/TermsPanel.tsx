import { useState } from 'react'
import { Alert, Box, Button, Card, CircularProgress, Link, Stack, Typography } from '@mui/material'
import CheckCircleOutlineRoundedIcon from '@mui/icons-material/CheckCircleOutlineRounded'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { getTosAcceptance, recordTosAcceptance } from '../api/endpoints'
import { acceptedCurrentTos } from '../api/types'
import { LEGAL_DOCS } from '../content/legal'
import { formatDateTime } from '../utils/format'
import { LegalDocModal } from './LegalDocModal'
import { TosAgreement } from './TosAgreement'
import { line, MONO } from './landing/landingTokens'

const TOS_VERSION = LEGAL_DOCS.terms.version

const effectiveFormatter = new Intl.DateTimeFormat('en-US', { dateStyle: 'long', timeZone: 'UTC' })

function effective(version: string): string {
  const date = new Date(`${version}T00:00:00Z`)
  return Number.isNaN(date.getTime()) ? version : effectiveFormatter.format(date)
}

const DOCUMENTS: { slug: string; note: string }[] = [
  { slug: 'terms', note: `Effective ${effective(TOS_VERSION)}` },
  { slug: 'aup', note: 'Part of the Terms of Service' },
  { slug: 'privacy', note: 'How we handle your data' },
]

export function TermsPanel() {
  const queryClient = useQueryClient()
  const [checked, setChecked] = useState(false)
  const [openSlug, setOpenSlug] = useState<string | null>(null)

  const acceptance = useQuery({ queryKey: ['tos-acceptance'], queryFn: getTosAcceptance })
  const accept = useMutation({
    mutationFn: () => recordTosAcceptance(TOS_VERSION),
    onSuccess: (record) => queryClient.setQueryData(['tos-acceptance'], record),
  })

  if (acceptance.isLoading) {
    return (
      <Card sx={{ p: 4, display: 'grid', placeItems: 'center' }}>
        <CircularProgress size={22} />
      </Card>
    )
  }

  const record = acceptance.data
  const acceptedVersion = record?.version ?? null
  const current = acceptedCurrentTos(record)
  const cli = (
    <Box component="span" sx={{ fontFamily: MONO, fontSize: '0.9em' }}>
      freepod
    </Box>
  )

  return (
    <Card sx={{ p: 3 }}>
      <Stack spacing={2.5}>
        <Box>
          <Typography variant="h6">Terms</Typography>
          {!acceptedVersion && (
            <Typography color="text.secondary" sx={{ fontSize: 14, maxWidth: 620 }}>
              Accept these before you create your first deployment, from the dashboard or with
              the {cli} CLI. You accept them once, not for each deployment.
            </Typography>
          )}
        </Box>

        {acceptance.isError && (
          <Alert severity="error" sx={{ borderRadius: '11px' }}>
            Could not load your acceptance of the terms. Reload the page to try again.
          </Alert>
        )}

        {acceptedVersion && (
          <Stack direction="row" spacing={1.5} alignItems="flex-start">
            <CheckCircleOutlineRoundedIcon sx={{ color: 'success.main', mt: '1px' }} />
            <Typography>
              You accepted the terms effective {effective(acceptedVersion)}, on{' '}
              {formatDateTime(record?.accepted_at)}.
            </Typography>
          </Stack>
        )}

        <Box component="ul" sx={{ listStyle: 'none', m: 0, p: 0, borderTop: `1px solid ${line.soft}` }}>
          {DOCUMENTS.map(({ slug, note }) => (
            <Box
              component="li"
              key={slug}
              sx={{
                display: 'flex',
                flexWrap: 'wrap',
                justifyContent: 'space-between',
                gap: 1,
                py: 1.75,
                borderBottom: `1px solid ${line.soft}`,
              }}
            >
              <Link component="button" type="button" underline="hover" onClick={() => setOpenSlug(slug)}>
                {LEGAL_DOCS[slug].title}
              </Link>
              <Typography color="text.secondary" sx={{ fontSize: 14 }}>
                {note}
              </Typography>
            </Box>
          ))}
        </Box>

        {!current && !acceptance.isError && (
          <>
            {acceptedVersion && (
              <Typography color="text.secondary" sx={{ fontSize: 14 }}>
                The terms have changed since you accepted them.
              </Typography>
            )}
            <Box sx={{ maxWidth: 620 }}>
              <TosAgreement checked={checked} onChange={setChecked} />
            </Box>
            {accept.isError && (
              <Alert severity="error" sx={{ borderRadius: '11px' }}>
                Your acceptance was not recorded: {accept.error.message}
              </Alert>
            )}
            <Box>
              <Button
                variant="contained"
                disabled={!checked || accept.isPending}
                onClick={() => accept.mutate()}
              >
                Accept the terms
              </Button>
            </Box>
          </>
        )}
      </Stack>
      <LegalDocModal slug={openSlug} onClose={() => setOpenSlug(null)} />
    </Card>
  )
}
