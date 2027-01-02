import { Button } from '@mui/material'
import { Link as RouterLink, useLocation } from 'react-router-dom'
import type { Deployment } from '../../api/types'
import { AmberNotice } from './AmberNotice'
import { billingNotice } from './billingNotice'
import { useBilling } from './useBilling'

/** Says what is used up, or nearly, and what that means for the account's apps. */
export function BillingNotice({ userId, deployments }: { userId: number | undefined; deployments: Deployment[] }) {
  const { pathname } = useLocation()
  const billing = useBilling(userId)
  const notice = billing.data && billingNotice(billing.data, deployments)
  if (!notice) return null
  const { label, ...target } = notice.action
  const here = 'to' in target && target.to === pathname
  const link = 'to' in target ? { component: RouterLink, to: target.to } : { href: target.href }
  return (
    <AmberNotice title={notice.title} action={!here && <Button variant="outlined" size="small" {...link}>{label}</Button>}>
      {notice.text}
    </AmberNotice>
  )
}
