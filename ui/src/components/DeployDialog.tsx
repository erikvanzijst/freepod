import { Dialog, DialogContent } from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useMemo, useState } from 'react'
import { createDeployment, updateDeployment, listTemplates, listPlans, getDeployment, getTosAcceptance, recordTosAcceptance } from '../api/endpoints'
import { ApiError } from '../api/client'
import { acceptedCurrentTos } from '../api/types'
import type { Deployment, Plan, ProductSummary, ProductTemplate } from '../api/types'
import { validateUserValues } from './UserValuesForm'
import type { VarSubmission } from './UserValuesForm'
import { DeployDialogContent } from './DeployDialogContent'
import { findPlan } from './useInstallRequest'
import { LEGAL_DOCS } from '../content/legal'
import { DeploymentIdentityFields } from './deployment/DeploymentIdentityFields'
import { identityDraft, identityPayload, withManagedValues, type IdentityDraft } from './deployment/identityDraft'
import { immutableValueMessage } from './deployment/immutableValue'

// Version (effective date) of the Terms of Service this build displays; recorded
// as the user's acceptance on first launch. Sourced from the bundled document so
// it stays in lockstep with the text shown in the agreement modal.
const TOS_VERSION = LEGAL_DOCS.terms.version

// An install's hostname label starts as the product's slug, or its name
// reduced to a label where it has none.
function hostnamePrefill(product: ProductSummary): string {
  return product.slug ?? product.name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')
}

interface DeployDialogProps {
  product: ProductSummary
  userId: number
  onClose: () => void
  deployment?: Deployment
  /** The name of a plan to preselect, e.g. the one chosen on the app's public page. */
  initialPlan?: string
  /** Called instead of `onClose` once a new deployment launches. */
  onLaunched?: () => void
  /** The owner's name, for an install's "Your name" field. */
  namePrefill?: string
  /** The owner's handle, for an install's "Username" field. */
  usernamePrefill?: string
}

export function DeployDialog({ product, userId, onClose, deployment, initialPlan, onLaunched, namePrefill, usernamePrefill }: DeployDialogProps) {
  const queryClient = useQueryClient()
  const [userValues, setUserValues] = useState<Record<string, unknown> | null>(null)
  const [vars, setVars] = useState<Record<string, VarSubmission>>({})
  const [formError, setFormError] = useState<string | null>(null)
  const [userValuesErrors, setUserValuesErrors] = useState<string[]>([])
  const [hostnameValid, setHostnameValid] = useState(true)
  const [requiredFilled, setRequiredFilled] = useState(true)
  const [selectedPlanTemplateId, setSelectedPlanTemplateId] = useState<number | null>(null)
  const [tosAccepted, setTosAccepted] = useState(false)
  const [identity, setIdentity] = useState<IdentityDraft | null>(deployment ? identityDraft(deployment) : null)
  const [nameError, setNameError] = useState<string | undefined>()

  const isEditMode = Boolean(deployment)

  const templatesQuery = useQuery({
    queryKey: ['templates', product.id],
    queryFn: () => listTemplates(product.id),
    enabled: !isEditMode,
  })

  const plansQuery = useQuery({
    queryKey: ['plans', product.id],
    queryFn: () => listPlans(product.id),
    enabled: !isEditMode,
  })

  // Launching and updating both need the current terms accepted; an older
  // acceptance stops counting once they change.
  const tosAcceptanceQuery = useQuery({
    queryKey: ['tos-acceptance'],
    queryFn: getTosAcceptance,
  })
  const hasAcceptedTos = acceptedCurrentTos(tosAcceptanceQuery.data)
  const tosChanged = Boolean(tosAcceptanceQuery.data?.version) && !hasAcceptedTos

  // Recorded as its own user-level resource before the deployment request.
  // If recording fails (the terms changed again -> 409), the error surfaces
  // and nothing is deployed.
  const settleTos = async () => {
    if (hasAcceptedTos) return
    if (!tosAccepted) throw new Error('Agree to the terms below to continue.')
    await recordTosAcceptance(TOS_VERSION)
    queryClient.invalidateQueries({ queryKey: ['tos-acceptance'] })
  }

  // The deployment's own read, which the listing cannot answer: vars and
  // `pending` are reported per deployment, not inlined into a list. Needed
  // here to prefill the form -- a sensitive var arrives with no value, which
  // is what tells the field to render as "currently set".
  const deploymentQuery = useQuery({
    queryKey: ['deployment', userId, deployment?.id],
    queryFn: () => getDeployment(userId, deployment!.id),
    enabled: isEditMode && Boolean(deployment?.id),
  })
  const currentVars = deploymentQuery.data?.vars ?? null
  const varsPending = deploymentQuery.data?.pending === true
  // The fresh read, so a take-over shows at once.
  const current = deploymentQuery.data ?? deployment

  const canonicalTemplate: ProductTemplate | undefined = useMemo(() => {
    return templatesQuery.data?.find((t) => t.id === product.template_id)
  }, [templatesQuery.data, product.template_id])

  const activeTemplate: ProductTemplate | undefined = isEditMode
    ? deployment!.desired_template
    : canonicalTemplate

  const plans: Plan[] = useMemo(() => {
    if (isEditMode) {
      // Show the deployment's current plan as a read-only display
      const plan = deployment?.subscription?.plan_template?.plan
      return plan ? [{ ...plan, template: deployment?.subscription?.plan_template ?? null }] : []
    }
    return (plansQuery.data ?? []).filter((p) => p.template_id != null)
  }, [isEditMode, deployment, plansQuery.data])

  // The user's choice wins, then a requested plan, then the only plan there is.
  const effectivePlanTemplateId = useMemo(() => {
    if (isEditMode) return null
    if (selectedPlanTemplateId) return selectedPlanTemplateId
    const requested = findPlan(plans, initialPlan)
    if (requested?.template_id) return requested.template_id
    if (plans.length === 1 && plans[0].template_id) return plans[0].template_id
    return null
  }, [isEditMode, selectedPlanTemplateId, plans, initialPlan])

  const createMutation = useMutation({
    mutationFn: async (payload: {
      templateId: number
      userValuesJson?: object
      planTemplateId?: number
      vars?: Record<string, VarSubmission>
    }) => {
      await settleTos()
      return createDeployment(userId, {
        desired_template_id: payload.templateId,
        user_values_json: payload.userValuesJson,
        plan_template_id: payload.planTemplateId,
        vars: payload.vars,
      })
    },
    onSuccess: (data) => {
      queryClient.invalidateQueries({ queryKey: ['deployments'] })
      if (data.checkout_url) {
        window.location.href = data.checkout_url
      } else if (onLaunched) {
        onLaunched()
      } else {
        onClose()
      }
    },
    onError: (error: Error) => {
      const errorMsg = error.message
      if (errorMsg.startsWith('vars.')) {
        // A rejected var names the key it rejected, so the form can match it to
        // a field and say what is wrong beneath it. Re-running the chart-side
        // validation here would find nothing: a var is not a chart value.
        setUserValuesErrors([errorMsg])
      } else if (errorMsg.includes('user_values_json') || errorMsg.includes('validation')) {
        const validationErrors = validateUserValues(
          activeTemplate?.values_schema_json ?? null,
          userValues,
        )
        setUserValuesErrors(validationErrors.length > 0 ? validationErrors : [errorMsg])
      } else {
        setFormError(error.message)
      }
    },
  })

  const updateMutation = useMutation({
    mutationFn: async (payload: {
      templateId: number
      userValuesJson?: Record<string, unknown>
      vars?: Record<string, VarSubmission>
      identity?: ReturnType<typeof identityPayload>
    }) => {
      await settleTos()
      return updateDeployment(userId, deployment!.id, {
        desired_template_id: payload.templateId,
        user_values_json: payload.userValuesJson && current ? withManagedValues(current, payload.userValuesJson) : undefined,
        vars: payload.vars,
        ...payload.identity,
      })
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['deployments'] })
      queryClient.invalidateQueries({ queryKey: ['deployment', userId, deployment?.id] })
      onClose()
    },
    onError: (error: Error) => {
      const errorMsg = error.message
      if (error instanceof ApiError && error.code === 'name_in_use') {
        setNameError('You already have an app with this name.')
      } else if (error instanceof ApiError && error.code === 'invalid_name') {
        setNameError(errorMsg)
      } else if (error instanceof ApiError && error.code === 'immutable_value') {
        setFormError(immutableValueMessage(errorMsg, activeTemplate?.values_schema_json))
      } else if (errorMsg.includes('not in ready state')) {
        setFormError('This deployment cannot be updated right now. It may be provisioning or was modified by another process.')
      } else if (errorMsg.startsWith('vars.')) {
        // See the create mutation: a var error belongs beside its field.
        setUserValuesErrors([errorMsg])
      } else if (errorMsg.includes('user_values_json') || errorMsg.includes('validation')) {
        const validationErrors = validateUserValues(
          activeTemplate?.values_schema_json ?? null,
          userValues,
        )
        setUserValuesErrors(validationErrors.length > 0 ? validationErrors : [errorMsg])
      } else {
        setFormError(error.message)
      }
    },
  })

  const takeOverMutation = useMutation({
    mutationFn: (key: string) =>
      updateDeployment(userId, deployment!.id, {
        managed_fields: (current?.managed_fields ?? []).filter((k) => k !== key),
      }),
    onSuccess: (updated) => {
      queryClient.setQueryData(['deployment', userId, deployment?.id], updated)
      queryClient.invalidateQueries({ queryKey: ['deployments'] })
    },
    onError: (error: Error) => setFormError(error.message),
  })

  const activeMutation = isEditMode ? updateMutation : createMutation

  const handleLaunch = useCallback(() => {
    const templateId = isEditMode ? deployment!.desired_template_id : product.template_id
    if (!templateId) return

    if (activeTemplate?.values_schema_json) {
      const validationErrors = validateUserValues(
        activeTemplate.values_schema_json as Record<string, unknown>,
        userValues,
      )
      if (validationErrors.length > 0) {
        setUserValuesErrors(validationErrors)
        return
      }
    }

    setUserValuesErrors([])
    const valuesToSend = userValues ?? {}
    // Omitted rather than sent empty, so a product whose schema marks nothing
    // runtime submits exactly the payload it always did.
    const varsToSend = Object.keys(vars).length > 0 ? vars : undefined
    if (isEditMode) {
      if (identity && !identity.name.trim()) {
        setNameError('Give the app a name.')
        return
      }
      setNameError(undefined)
      updateMutation.mutate({
        templateId,
        userValuesJson: valuesToSend,
        vars: varsToSend,
        identity: identity && current ? identityPayload(current, identity) : undefined,
      })
    } else {
      createMutation.mutate({
        templateId,
        userValuesJson: valuesToSend,
        planTemplateId: effectivePlanTemplateId ?? undefined,
        vars: varsToSend,
      })
    }
  }, [product.template_id, deployment, current, identity, isEditMode, activeTemplate, userValues, vars, effectivePlanTemplateId, createMutation, updateMutation])

  // Applying staged vars is an ordinary redeploy: the release the platform
  // mints captures whatever the deployment's vars currently are. Nothing about
  // the form is submitted, so a half-edited field cannot ride along.
  const handleApplyPendingVars = useCallback(() => {
    const templateId = deployment?.desired_template_id
    if (!templateId) return
    updateMutation.mutate({ templateId })
  }, [deployment, updateMutation])

  const initialValuesJson = isEditMode
    ? (deployment!.user_values_json as Record<string, unknown> | null) ?? null
    : null

  // Widen dialog when there are multiple plans
  const dialogMaxWidth = !isEditMode && plans.length > 2 ? 'md' as const : 'sm' as const

  return (
    <Dialog open onClose={onClose} maxWidth={dialogMaxWidth} fullWidth>
      <DialogContent sx={{ pt: 3 }}>
        <DeployDialogContent
          product={product}
          valuesSchemaJson={
            (activeTemplate?.values_schema_json as Record<string, unknown> | null) ?? null
          }
          initialValuesJson={initialValuesJson}
          onChange={setUserValues}
          onVarsChange={setVars}
          initialVars={currentVars}
          varsPending={varsPending}
          onApplyPendingVars={isEditMode ? handleApplyPendingVars : undefined}
          applyingPendingVars={updateMutation.isPending}
          onHostnameValidationChange={setHostnameValid}
          onRequiredFilledChange={setRequiredFilled}
          onLaunch={handleLaunch}
          onCancel={onClose}
          launchDisabled={
            activeMutation.isPending ||
            !activeTemplate ||
            !hostnameValid ||
            !requiredFilled ||
            (!isEditMode && !effectivePlanTemplateId) ||
            tosAcceptanceQuery.isLoading ||
            (!hasAcceptedTos && !tosAccepted)
          }
          launchHint={requiredFilled ? undefined : 'Fill in every field marked * to continue.'}
          launchPending={activeMutation.isPending}
          formError={formError}
          userValuesErrors={userValuesErrors}
          noTemplateWarning={!isEditMode && !templatesQuery.isLoading && !canonicalTemplate}
          loading={!isEditMode && (templatesQuery.isLoading || plansQuery.isLoading)}
          deploymentId={deployment?.id}
          hostnamePrefill={isEditMode ? undefined : hostnamePrefill(product)}
          namePrefill={isEditMode ? undefined : namePrefill}
          usernamePrefill={isEditMode ? undefined : usernamePrefill}
          submitLabel={isEditMode ? 'Update' : 'Launch'}
          plans={plans}
          selectedPlanTemplateId={isEditMode ? (deployment?.subscription?.plan_template?.id ?? null) : effectivePlanTemplateId}
          onSelectPlan={isEditMode ? undefined : (planTemplateId) => setSelectedPlanTemplateId(planTemplateId)}
          showTosAgreement={!tosAcceptanceQuery.isLoading && !hasAcceptedTos}
          tosChanged={tosChanged}
          tosAccepted={tosAccepted}
          onTosAcceptedChange={setTosAccepted}
          beforeValues={
            current && identity ? (
              <DeploymentIdentityFields
                deployment={current}
                value={identity}
                onChange={(next) => {
                  setIdentity(next)
                  setNameError(undefined)
                }}
                nameError={nameError}
                onTakeOver={(key) => takeOverMutation.mutate(key)}
                takingOver={takeOverMutation.isPending}
              />
            ) : undefined
          }
          managedKeys={current?.managed_fields}
          onTakeOver={(key) => takeOverMutation.mutate(key)}
          takingOver={takeOverMutation.isPending}
        />
      </DialogContent>
    </Dialog>
  )
}
