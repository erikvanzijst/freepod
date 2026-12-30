import { requestBlob, requestForm, requestJson, requestMultipart } from './client'
import type { Feedback, FeedbackList, FeedbackState, FeedbackSubmission, FeedbackTopic, UnsubscribeState } from './types'
import type { AccessEntry, AccessList, Delegations, Deployment, DeploymentCreateResponse, DeploymentDatabase, GitConnection, GitHubConnectStart, GitHubInstallation, HostnameCheckResult, Plan, PlanTemplatePayload, PlanTemplateVersion, Product, ProductListing, ProductRelease, ProductTemplate, ProductVisibility, SftpCredentials, SshKey, Handle, TosAcceptance, UsageQuery, UsageReport, User, VarWrite } from './types'

export function getMe() {
  return requestJson<User>('/me')
}

export function getTosAcceptance() {
  return requestJson<TosAcceptance>('/me/tos-acceptance')
}

export function recordTosAcceptance(version: string) {
  return requestJson<TosAcceptance>('/me/tos-acceptance', {
    method: 'POST',
    body: JSON.stringify({ version }),
  })
}

export function getMyHandle() {
  return requestJson<Handle>('/me/handle')
}

/**
 * Claim the account's permanent handle. Refused with `handle_already_claimed`
 * for a different handle once one is held — there is no way back. With
 * `dryRun`, every check runs and nothing is stored: the availability check.
 */
export function claimHandle(handle: string, { dryRun = false, signal }: { dryRun?: boolean; signal?: AbortSignal } = {}) {
  return requestJson<Handle>(dryRun ? '/me/handle?dry_run=1' : '/me/handle', {
    method: 'POST',
    body: JSON.stringify({ handle }),
    signal,
  })
}

export function listUsers() {
  return requestJson<User[]>('/users')
}

/**
 * List the products the caller may see: public products for anonymous
 * visitors and regular users, every non-deleted product for admins.
 */
export function listProducts() {
  return requestJson<Product[]>('/products')
}

export function createProduct(
  payload: {
    name: string
    tagline?: string | null
    description?: string | null
    license?: string | null
    category?: string | null
    replaces?: string | null
    visibility?: ProductVisibility
  },
  iconFile?: File,
) {
  if (iconFile) {
    return requestMultipart<Product>('/products', payload, { field: 'icon', file: iconFile })
  }
  return requestJson<Product>('/products', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

/** The store listing behind a product's public app page. Readable anonymously. */
export function getProductListing(productId: number) {
  return requestJson<ProductListing>(`/products/${productId}/listing`)
}

/** A product's release notes, newest first. Readable anonymously. */
export function listReleases(productId: number) {
  return requestJson<ProductRelease[]>(`/products/${productId}/releases`)
}

export function deleteProduct(productId: number) {
  return requestJson<null>(`/products/${productId}`, { method: 'DELETE' })
}

export function updateProduct(
  productId: number,
  payload: {
    name?: string
    tagline?: string | null
    description?: string | null
    license?: string | null
    template_id?: number
    category?: string | null
    replaces?: string | null
    visibility?: ProductVisibility
  },
  iconFile?: File,
) {
  if (iconFile) {
    return requestMultipart<Product>(
      `/products/${productId}`,
      payload,
      { field: 'icon', file: iconFile },
      {},
      'PUT',
    )
  }
  return requestJson<Product>(`/products/${productId}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  })
}

export function updateProductTemplate(productId: number, templateId: number) {
  return updateProduct(productId, { template_id: templateId })
}

export function listTemplates(productId: number) {
  return requestJson<ProductTemplate[]>(`/products/${productId}/templates`)
}

export function createTemplate(
  productId: number,
  payload: { chart_ref: string; chart_version: string; values_schema_json?: object; system_values_json?: object },
) {
  return requestJson<ProductTemplate>(`/products/${productId}/templates`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function deleteTemplate(productId: number, templateId: number) {
  return requestJson<null>(`/products/${productId}/templates/${templateId}`, {
    method: 'DELETE',
  })
}

export function listPlans(productId: number) {
  return requestJson<Plan[]>(`/products/${productId}/plans`)
}

export function createPlan(productId: number, payload: { name: string; sort_order?: number | null }) {
  return requestJson<Plan>(`/products/${productId}/plans`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function updatePlan(planId: number, payload: { name?: string; template_id?: number; sort_order?: number | null }) {
  return requestJson<Plan>(`/plans/${planId}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  })
}

export function deletePlan(planId: number) {
  return requestJson<null>(`/plans/${planId}`, { method: 'DELETE' })
}

export function listPlanTemplates(planId: number) {
  return requestJson<PlanTemplateVersion[]>(`/plans/${planId}/templates`)
}

export function createPlanTemplate(planId: number, payload: PlanTemplatePayload) {
  return requestJson<PlanTemplateVersion>(`/plans/${planId}/templates`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function listAllDeployments() {
  return requestJson<Deployment[]>('/deployments')
}

export function getDeployment(userId: number, deploymentId: string) {
  return requestJson<Deployment>(`/users/${userId}/deployments/${deploymentId}`)
}

export function getDeploymentSftp(userId: number, deploymentId: string) {
  return requestJson<SftpCredentials>(`/users/${userId}/deployments/${deploymentId}/sftp`)
}

export function getDeploymentDatabase(userId: number, deploymentId: string) {
  return requestJson<DeploymentDatabase>(
    `/users/${userId}/deployments/${deploymentId}/database`,
  )
}

export function getDeploymentAccess(userId: number, deploymentId: string) {
  return requestJson<AccessList>(`/users/${userId}/deployments/${deploymentId}/access`)
}

export function addDeploymentAccess(userId: number, deploymentId: string, email: string) {
  return requestJson<AccessEntry>(`/users/${userId}/deployments/${deploymentId}/access`, {
    method: 'POST',
    body: JSON.stringify({ email }),
  })
}

export function removeDeploymentAccess(userId: number, deploymentId: string, entryId: string) {
  return requestJson<null>(`/users/${userId}/deployments/${deploymentId}/access/${entryId}`, {
    method: 'DELETE',
  })
}

export function listDeployments(userId: number) {
  return requestJson<Deployment[]>(`/users/${userId}/deployments`)
}

export function createDeployment(
  userId: number,
  payload: {
    desired_template_id: number
    user_values_json?: object
    plan_template_id?: number
    vars?: Record<string, VarWrite>
  },
) {
  return requestJson<DeploymentCreateResponse>(`/users/${userId}/deployments`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function updateDeployment(
  userId: number,
  deploymentId: string,
  payload: {
    desired_template_id?: number
    user_values_json?: object
    // Passed through explicitly: an update that omits it drops the release's
    // link to the build that produced the running image.
    build_id?: string | null
    vars?: Record<string, VarWrite>
    name?: string
    description?: string | null
    /** Base64 PNG, JPEG or WebP; null resets to the product's. */
    icon?: string | null
    /** Sent only to take a field over from `.freepod.json`. */
    managed_fields?: string[]
  },
) {
  return requestJson<Deployment>(`/users/${userId}/deployments/${deploymentId}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  })
}

/** Stop a ready deployment, keeping its data. Applied in the background. */
export function stopDeployment(userId: number, deploymentId: string) {
  return requestJson<Deployment>(`/users/${userId}/deployments/${deploymentId}/stop`, { method: 'POST' })
}

/** Start a deployment its owner stopped. Applied in the background. */
export function startDeployment(userId: number, deploymentId: string) {
  return requestJson<Deployment>(`/users/${userId}/deployments/${deploymentId}/start`, { method: 'POST' })
}

export function deleteDeployment(userId: number, deploymentId: string) {
  return requestJson<null>(`/users/${userId}/deployments/${deploymentId}`, {
    method: 'DELETE',
  })
}

/** With `deployment`, the name is checked as that deployment's update would check it. */
export function checkHostname(fqdn: string, deployment?: string) {
  const query = deployment ? `?deployment=${encodeURIComponent(deployment)}` : ''
  return requestJson<HostnameCheckResult>(`/hostnames/${encodeURIComponent(fqdn)}${query}`)
}

export function getCnameTarget() {
  return requestJson<string>('/cname-target')
}

export function listSshKeys(userId: number) {
  return requestJson<SshKey[]>(`/users/${userId}/ssh-keys`)
}

export function addSshKey(userId: number, payload: { public_key: string; label?: string }) {
  return requestJson<SshKey>(`/users/${userId}/ssh-keys`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

/**
 * Revoke one key. The fingerprint is encoded rather than interpolated raw:
 * it is unpadded base64, so about half of all fingerprints contain a `/`.
 */
export function deleteSshKey(userId: number, fingerprint: string) {
  return requestJson<null>(
    `/users/${userId}/ssh-keys/${encodeURIComponent(fingerprint)}`,
    { method: 'DELETE' },
  )
}

export function listDelegations(userId: number) {
  return requestJson<Delegations>(`/users/${userId}/delegations`)
}

export function addToSelection(userId: number, delegateId: string, deploymentId: string) {
  return requestJson<null>(`/users/${userId}/deployments/${delegateId}/delegation/${deploymentId}`, {
    method: 'PUT',
  })
}

export function removeFromSelection(userId: number, delegateId: string, deploymentId: string) {
  return requestJson<null>(`/users/${userId}/deployments/${delegateId}/delegation/${deploymentId}`, {
    method: 'DELETE',
  })
}

export function listGitConnections(userId: number) {
  return requestJson<GitConnection[]>(`/users/${userId}/git`)
}

export function startGitHubConnect(userId: number) {
  return requestJson<GitHubConnectStart>(`/users/${userId}/git/github/connect`, { method: 'POST' })
}

export function listGitHubInstallations(userId: number) {
  return requestJson<GitHubInstallation[]>(`/users/${userId}/git/github/installations`)
}

export function disconnectGitHub(userId: number) {
  return requestJson<null>(`/users/${userId}/git/github`, { method: 'DELETE' })
}

function usageParams(query: UsageQuery) {
  const params = new URLSearchParams({
    start: query.start.toISOString(),
    end: query.end.toISOString(),
    bucket: query.bucket,
    group_by: query.groupBy.join(','),
  })
  if (query.deploymentId) params.set('deployment_id', query.deploymentId)
  return params
}

export function getUsage(userId: number, query: UsageQuery) {
  return requestJson<UsageReport>(`/users/${userId}/usage?${usageParams(query)}`)
}

/** The same report as CSV, for opening in a spreadsheet. */
export function getUsageCsv(userId: number, query: UsageQuery) {
  return requestBlob(`/users/${userId}/usage?${usageParams(query)}`, 'text/csv')
}

/** Usage across every account, or one when `userId` is given. Admin only. */
export function getAllUsage(query: UsageQuery, userId?: number) {
  const params = usageParams(query)
  if (userId != null) params.set('user_id', String(userId))
  return requestJson<UsageReport>(`/usage?${params}`)
}

export function getAllUsageCsv(query: UsageQuery, userId?: number) {
  const params = usageParams(query)
  if (userId != null) params.set('user_id', String(userId))
  return requestBlob(`/usage?${params}`, 'text/csv')
}

export function submitFeedback(submission: FeedbackSubmission) {
  const form = new FormData()
  form.append('topic', submission.topic)
  form.append('message', submission.message)
  form.append('page', submission.page)
  if (submission.userAgent) form.append('user_agent', submission.userAgent)
  if (submission.viewport) form.append('viewport', submission.viewport)
  if (submission.uiBuild) form.append('ui_build', submission.uiBuild)
  form.append('diagnostics', JSON.stringify(submission.diagnostics ?? []))
  if (submission.screenshot) form.append('screenshot', submission.screenshot, 'screenshot.jpg')
  return requestForm<{ id: number }>('/feedback', form)
}

export function listFeedback({
  state = 'open',
  topic,
  offset = 0,
  limit = 50,
}: { state?: FeedbackState; topic?: FeedbackTopic | null; offset?: number; limit?: number } = {}) {
  const params = new URLSearchParams({ state, offset: String(offset), limit: String(limit) })
  if (topic) params.set('topic', topic)
  return requestJson<FeedbackList>(`/feedback?${params}`)
}

export function getFeedback(id: number) {
  return requestJson<Feedback>(`/feedback/${id}`)
}

export function getFeedbackScreenshot(id: number) {
  return requestBlob(`/feedback/${id}/screenshot`, 'image/*')
}

export function setFeedbackResolved(id: number, resolved: boolean) {
  return requestJson<Feedback>(`/feedback/${id}`, { method: 'PATCH', body: JSON.stringify({ resolved }) })
}

/** What the unsubscribe link of a sent email stands for. Needs no session. */
export function getUnsubscribe(id: string) {
  return requestJson<UnsubscribeState>(`/unsubscribe/${encodeURIComponent(id)}`)
}

export function setUnsubscribed(id: string, unsubscribed: boolean) {
  return requestJson<UnsubscribeState>(`/unsubscribe/${encodeURIComponent(id)}`, {
    method: 'PUT',
    body: JSON.stringify({ unsubscribed }),
  })
}
