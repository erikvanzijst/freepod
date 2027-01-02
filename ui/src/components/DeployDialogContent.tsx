import {
  Alert,
  Avatar,
  Box,
  Button,
  Stack,
  Typography,
} from '@mui/material'
import { resolveApiPath } from '../api/client'
import type { ReactNode } from 'react'
import type { ProductSummary } from '../api/types'
import { UserValuesForm } from './UserValuesForm'
import type { VarSubmission } from './UserValuesForm'
import { PendingVarsNotice } from './PendingVarsNotice'
import { TosAgreement } from './TosAgreement'

interface DeployDialogContentProps {
  product: ProductSummary
  valuesSchemaJson: Record<string, unknown> | null
  initialValuesJson: Record<string, unknown> | null
  onChange: (userValues: Record<string, unknown> | null) => void
  onVarsChange?: (vars: Record<string, VarSubmission>) => void
  initialVars?: Record<string, { value?: string; sensitive: boolean }> | null
  /** Whether a rollout would change the running pod's environment. */
  varsPending?: boolean
  onApplyPendingVars?: () => void
  applyingPendingVars?: boolean
  onHostnameValidationChange?: (valid: boolean) => void
  onRequiredFilledChange?: (filled: boolean) => void
  onLaunch?: () => void
  onCancel?: () => void
  launchDisabled?: boolean
  /** Why Launch is disabled, when the reason is something the user can fix. */
  launchHint?: string
  launchPending?: boolean
  formError?: string | null
  userValuesErrors?: string[]
  noTemplateWarning?: boolean
  loading?: boolean
  /** The deployment being edited, if any. */
  deploymentId?: string
  /** The hostname label an install dialog starts with, e.g. the app's slug. */
  hostnamePrefill?: string
  namePrefill?: string
  usernamePrefill?: string
  submitLabel?: string
  readOnly?: boolean
  /** Rendered under the header, e.g. what the app offers. */
  intro?: ReactNode
  /** Leaves only the header, the intro and Cancel: there is nothing to fill in. */
  introOnly?: boolean
  showTosAgreement?: boolean
  tosAccepted?: boolean
  /** The terms were accepted once and have changed since. */
  tosChanged?: boolean
  onTosAcceptedChange?: (accepted: boolean) => void
  /** Rendered above the app settings, e.g. the deployment's identity. */
  beforeValues?: ReactNode
  managedKeys?: string[]
  onTakeOver?: (key: string) => void
  takingOver?: boolean
}

export function DeployDialogContent({
  product,
  valuesSchemaJson,
  initialValuesJson,
  onChange,
  onVarsChange,
  initialVars,
  varsPending,
  onApplyPendingVars,
  applyingPendingVars,
  onHostnameValidationChange,
  onRequiredFilledChange,
  onLaunch,
  onCancel,
  launchDisabled,
  launchHint,
  launchPending,
  formError,
  userValuesErrors = [],
  noTemplateWarning,
  loading,
  deploymentId,
  hostnamePrefill,
  namePrefill,
  usernamePrefill,
  submitLabel = 'Launch',
  readOnly,
  intro,
  introOnly = false,
  showTosAgreement,
  tosAccepted = false,
  tosChanged = false,
  onTosAcceptedChange,
  beforeValues,
  managedKeys,
  onTakeOver,
  takingOver,
}: DeployDialogContentProps) {
  return (
    <>
      <Stack direction="row" spacing={2} alignItems="center" sx={{ mb: 2 }}>
        <Avatar
          src={product.icon_url ? resolveApiPath(product.icon_url) : undefined}
          alt={product.name}
          variant="rounded"
          sx={{ width: 48, height: 48 }}
        >
          {product.name[0]}
        </Avatar>
        <Box>
          <Typography variant="h6">{product.name}</Typography>
          {product.tagline && (
            <Typography variant="body2" color="text.secondary">
              {product.tagline}
            </Typography>
          )}
        </Box>
      </Stack>

      {intro}

      {!introOnly && <Stack spacing={2}>
        {formError && <Alert severity="error">{formError}</Alert>}
        {varsPending && onApplyPendingVars && (
          <PendingVarsNotice
            pending
            onApply={onApplyPendingVars}
            applying={applyingPendingVars}
            disabled={readOnly}
          />
        )}
        {loading ? (
          <Typography color="text.secondary">Loading...</Typography>
        ) : noTemplateWarning ? (
          <Alert severity="warning">
            This product has no template configured yet.
          </Alert>
        ) : (
          <>
          {beforeValues}
          <UserValuesForm
            valuesSchemaJson={valuesSchemaJson}
            initialValuesJson={initialValuesJson}
            initialVars={initialVars}
            onChange={onChange}
            onVarsChange={onVarsChange}
            onHostnameValidationChange={onHostnameValidationChange}
            onRequiredFilledChange={onRequiredFilledChange}
            errors={userValuesErrors}
            deploymentId={deploymentId}
            hostnamePrefill={hostnamePrefill}
            namePrefill={namePrefill}
            usernamePrefill={usernamePrefill}
            readOnly={readOnly}
            managedKeys={managedKeys}
            onTakeOver={onTakeOver}
            takingOver={takingOver}
          />
          </>
        )}
      </Stack>}
      {showTosAgreement && !loading && !introOnly && (
        <Box sx={{ mt: 2.5 }}>
          {tosChanged && (
            <Typography variant="body2" sx={{ mb: 1 }}>
              Freepod's terms have changed since you accepted them. Please review and accept them
              to continue.
            </Typography>
          )}
          <TosAgreement checked={tosAccepted} onChange={(v) => onTosAcceptedChange?.(v)} />
        </Box>
      )}
      {(onCancel || onLaunch) && (
        <Stack direction="row" spacing={1} justifyContent="flex-end" alignItems="center" sx={{ mt: 3 }}>
          {launchHint && !introOnly && (
            <Typography variant="body2" color="text.secondary" sx={{ mr: 'auto' }}>
              {launchHint}
            </Typography>
          )}
          {onCancel && <Button onClick={onCancel} variant="outlined">{introOnly ? 'Close' : 'Cancel'}</Button>}
          {onLaunch && !introOnly && (
            <Button
              variant="contained"
              onClick={onLaunch}
              disabled={launchDisabled}
            >
              {launchPending ? `${submitLabel === 'Launch' ? 'Launching' : 'Updating'}...` : submitLabel}
            </Button>
          )}
        </Stack>
      )}
    </>
  )
}
