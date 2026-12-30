import { useEffect, type ReactNode } from 'react'
import { Link as RouterLink, useParams } from 'react-router-dom'
import { Alert, Box, Button, Stack, Typography } from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ApiError } from '../api/client'
import { getUnsubscribe, setUnsubscribed } from '../api/endpoints'
import { cardSurface, DISPLAY, fg, ink, primaryButtonSx, SANS } from '../components/landing/landingTokens'

function Message({ title, children }: { title: string; children: ReactNode }) {
  return (
    <>
      <Typography component="h1" sx={{ fontFamily: DISPLAY, fontSize: 30, fontWeight: 500, lineHeight: 1.2 }}>
        {title}
      </Typography>
      <Typography sx={{ color: fg.muted, fontSize: 17, lineHeight: 1.6 }}>{children}</Typography>
    </>
  )
}

function Choice({ id }: { id: string }) {
  const queryClient = useQueryClient()
  const key = ['unsubscribe', id]
  const { data, error, isPending } = useQuery({ queryKey: key, queryFn: () => getUnsubscribe(id), retry: false })
  const change = useMutation({
    mutationFn: (unsubscribed: boolean) => setUnsubscribed(id, unsubscribed),
    onSuccess: (state) => queryClient.setQueryData(key, state),
  })

  if (isPending) return null
  if (error) {
    const unknown = error instanceof ApiError && (error.status === 404 || error.status === 422)
    return unknown ? (
      <Message title="This link doesn't work">It may be incomplete. Please open it from the email again.</Message>
    ) : (
      <Message title="Something went wrong">We couldn't open this page. Please try again in a moment.</Message>
    )
  }

  const { description, unsubscribed } = data
  return (
    <>
      {unsubscribed ? (
        <Message title="You're unsubscribed">We no longer email you {description}.</Message>
      ) : change.isSuccess ? (
        <Message title="These emails are back on">We email you {description}.</Message>
      ) : (
        <Message title="Unsubscribe from these emails?">
          We email you {description}. You'll still get our other emails.
        </Message>
      )}
      {change.isError && <Alert severity="error">That didn't work. Please try again.</Alert>}
      <Button
        disabled={change.isPending}
        onClick={() => change.mutate(!unsubscribed)}
        sx={{ ...(unsubscribed ? { px: 2, ml: -2 } : primaryButtonSx), alignSelf: 'flex-start' }}
      >
        {unsubscribed ? 'Turn these emails back on' : 'Unsubscribe'}
      </Button>
    </>
  )
}

/**
 * Where the unsubscribe link in an email leads. Public: the id in the link is
 * all it takes. Only the button changes anything, because mail scanners open
 * links too.
 */
export function Unsubscribe() {
  const { id = '' } = useParams<{ id: string }>()

  useEffect(() => {
    const previous = document.title
    document.title = 'Unsubscribe · Freepod'
    return () => {
      document.title = previous
    }
  }, [])

  return (
    <Box sx={{ background: ink.base, color: fg.primary, fontFamily: SANS, minHeight: '100vh', px: 2, py: { xs: 4, md: 10 } }}>
      <Stack spacing={3} sx={{ maxWidth: 520, mx: 'auto' }}>
        <Stack component={RouterLink} to="/" direction="row" alignItems="center" spacing={1.25}>
          <Box component="img" src="/caelus.svg" alt="" sx={{ width: 30, height: 30 }} />
          <Typography sx={{ fontFamily: DISPLAY, fontWeight: 600, fontSize: 22, letterSpacing: '-0.02em', color: fg.primary }}>
            Freepod
          </Typography>
        </Stack>
        <Stack component="main" spacing={2} useFlexGap sx={{ ...cardSurface, borderRadius: '12px', p: { xs: 3, md: 4 } }}>
          <Choice key={id} id={id} />
        </Stack>
      </Stack>
    </Box>
  )
}

export default Unsubscribe
