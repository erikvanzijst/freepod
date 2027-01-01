import { useState, type FormEvent } from 'react'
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
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { grantCredit } from '../../api/endpoints'
import type { AccountBilling } from '../../api/types'
import { formatCents, parseEuros } from '../../utils/money'

const REASON_MAX = 200

export function GrantCreditDialog({ account, onClose }: { account: AccountBilling; onClose: () => void }) {
  const [amount, setAmount] = useState('')
  const [reason, setReason] = useState('')
  const queryClient = useQueryClient()
  const cents = parseEuros(amount)
  const grant = useMutation({
    mutationFn: () => grantCredit(account.user_id, { amount_cents: cents!, reason: reason.trim() }),
    onSuccess: async () => {
      void queryClient.invalidateQueries({ queryKey: ['billing', account.user_id] })
      await queryClient.invalidateQueries({ queryKey: ['admin-billing'] })
      onClose()
    },
  })
  const ready = cents !== null && reason.trim() !== '' && !grant.isPending

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (ready) grant.mutate()
  }

  return (
    <Dialog open onClose={onClose} maxWidth="xs" fullWidth>
      <form onSubmit={submit}>
        <DialogTitle sx={{ overflowWrap: 'anywhere' }}>Grant credit to {account.email}</DialogTitle>
        <DialogContent>
          <DialogContentText sx={{ mb: 2.5 }}>
            They now have {formatCents(account.credit_left_cents)}, and get an email about the new credit.
          </DialogContentText>
          <Stack spacing={2.5}>
            <TextField
              autoFocus
              fullWidth
              label="Amount"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
              error={amount.trim() !== '' && cents === null}
              helperText="Excluding VAT"
              slotProps={{
                input: { startAdornment: <InputAdornment position="start">€</InputAdornment> },
                htmlInput: { inputMode: 'decimal' },
              }}
            />
            <TextField
              fullWidth
              label="Reason"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              helperText="The customer sees this"
              slotProps={{ htmlInput: { maxLength: REASON_MAX } }}
            />
            {grant.isError && <Alert severity="error">{grant.error.message}</Alert>}
          </Stack>
        </DialogContent>
        <DialogActions sx={{ px: 3, pb: 2.5 }}>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="contained" disabled={!ready}>
            Grant{cents !== null && ` ${formatCents(cents)}`}
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  )
}
