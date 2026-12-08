import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { deleteSshKey } from '../../api/endpoints'
import type { SshKey } from '../../api/types'
import { ConfirmDeleteDialog } from '../ConfirmDeleteDialog'

/** Removing a key after the one confirmation every list of keys shares. Returns the dialog to render. */
export function useSshKeyRemoval(userId: number | undefined) {
  const queryClient = useQueryClient()
  const [target, setTarget] = useState<SshKey | null>(null)
  const mutation = useMutation({
    mutationFn: (fingerprint: string) => deleteSshKey(userId!, fingerprint),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['ssh-keys'] })
      setTarget(null)
    },
  })

  const dialog = target && (
    <ConfirmDeleteDialog
      subject="SSH key"
      name={target.label ?? target.fingerprint}
      consequence="Any machine holding this key will lose access."
      onConfirm={() => mutation.mutate(target.fingerprint)}
      onCancel={() => setTarget(null)}
    />
  )

  return { request: setTarget, dialog }
}
