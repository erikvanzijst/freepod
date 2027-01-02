export type IsoDate = string
export type DeploymentStatus = 'provisioning' | 'ready' | 'deleting' | 'deleted' | 'error'

export interface User {
  id: number
  email: string
  /** The account's name in Freepod's identity provider; null until it is known. */
  display_name?: string | null
  is_admin: boolean
  /** Ends every hostname the account deploys under; null until claimed. */
  handle?: string | null
  created_at: IsoDate
}

// The current user's Terms of Service acceptance status. `version` is null until
// they have accepted; `current_version` is the version deploying requires.
// Sourced from GET /api/me/tos-acceptance.
export interface TosAcceptance {
  version: string | null
  accepted_at: IsoDate | null
  current_version?: string
}

/** Whether the version deploying requires is the one accepted. */
export function acceptedCurrentTos(record: TosAcceptance | undefined): boolean {
  if (!record?.version) return false
  return !record.current_version || record.version === record.current_version
}

/**
 * The handle an account holds. `handle` and `suffix` are null until it claims
 * one. `suffix` is the exact text that follows an application label in this
 * account's hostnames, used as opaque text and never composed. `domain` is the
 * tenant domain and is reported either way, so the claim dialog can render the
 * address before there is a handle. Sourced from GET /api/me/handle.
 */
export interface Handle {
  handle: string | null
  suffix: string | null
  domain: string
}

/** Whether a product is offered to end users ('public'), offered through the API and CLI but kept out of the storefront ('unlisted'), or hidden ('admin'). */
export type ProductVisibility = 'public' | 'unlisted' | 'admin'

export interface Product {
  id: number
  name: string
  /** One-sentence blurb for the storefront. */
  tagline?: string | null
  /** The long description, as Markdown. */
  description?: string | null
  template_id?: number | null
  icon_url?: string | null
  category?: string | null
  replaces?: string | null
  visibility: ProductVisibility
  /** Catalog key joining this product to `products/catalog/<slug>/<slug>.yaml`; null for database-authored products. */
  slug?: string | null
  /** Whether the catalog owns this product. Written only by the reconciler; everything but `visibility` is read-only when true. */
  curated: boolean
  /** What an app costs in a typical month, excluding VAT; null when there is no estimate. */
  typical_cost_cents?: number | null
  created_at: IsoDate
}

/** A product nested inside another resource, such as a template or a deployment's template. */
export interface ProductSummary {
  id: number
  name: string
  slug?: string | null
  icon_url?: string | null
  tagline?: string | null
  template_id?: number | null
  /** Whether its apps' owners may change their name, description and icon. */
  own_identity?: boolean
}

export interface ProductTemplate {
  id: number
  product_id: number
  chart_ref: string
  chart_version: string
  chart_digest?: string | null
  system_values_json?: Record<string, unknown> | null
  values_schema_json?: Record<string, unknown> | null
  /** The upstream version this template deploys, when the catalog knows it. */
  version?: string | null
  created_at: IsoDate
  product: ProductSummary
}

export interface ListingFeature {
  title: string
  body: string
  /** A key into the UI's feature icon set; unknown keys render a generic icon. */
  icon: string
}

export type ListingLinkKind = 'website' | 'docs' | 'source' | 'releases' | 'ios' | 'android'

export interface ListingLink {
  label: string
  href: string
  kind: ListingLinkKind
}

export interface ScreenshotCredit {
  text: string
  href?: string | null
}

export interface ListingScreenshot {
  /** A small rendition for in-page display. */
  thumbnail_url: string
  /** The full-size rendition, for the viewer only. */
  url: string
  caption: string
  form: 'desktop' | 'mobile'
  credit?: ScreenshotCredit | null
}

/** `GET /products/{id}/listing`: the store listing, kept out of product reads. */
export interface ProductListing {
  product_id: number
  license?: string | null
  features: ListingFeature[]
  links: ListingLink[]
  screenshots: ListingScreenshot[]
  /** What it costs in a typical month, in euro cents excluding VAT. */
  typical_cost_cents?: number | null
  /** Whether the free allowance pays for this app. */
  free_allowance: boolean
  version?: string | null
  version_available_at?: IsoDate | null
}

/** A line of a bill, in euro cents excluding VAT: an app, or something that pays for it, below zero. */
export interface BillLine {
  description: string
  hostname: string | null
  /** Only on an app's line. */
  deployment_id: string | null
  net_cents: number
}

/** `GET /users/{id}/billing`: the current month so far. */
export interface Billing {
  month_start: IsoDate
  month_end: IsoDate
  lines: BillLine[]
  net_cents: number
  allowance_cents: number
  allowance_left_cents: number
  /** False when the allowance only pays for Custom apps. */
  allowance_covers_all: boolean
  credit_left_cents: number
  /** Which apps may run; `covered` are those that the allowance pays for. */
  runs: 'all' | 'covered' | 'none'
  nearly_used: 'allowance' | 'credit' | null
  apps: number
  /** Null without a maximum. */
  max_apps: number | null
  recorded_through: IsoDate | null
}

export interface Bill {
  /** Exclusive: February 1 for January's bill. */
  period_end: IsoDate
  lines: BillLine[]
  net_cents: number
}

/** What a closed month's bills add up to. */
export interface BilledMonth {
  period_end: IsoDate
  bills: number
  missing: number
  behind: { usage: string; recorded_through: IsoDate | null }[]
  used_cents: number
  allowance_cents: number
  credit_cents: number
  not_charged_cents: number
  not_charged_accounts: number
}

export interface AccountBilling {
  user_id: number
  email: string
  running: number
  stopped: number
  used_cents: number
  credit_left_cents: number
}

/** An app that nothing pays for and that was kept until a day that has passed. */
export interface PastDateApp {
  deployment_id: string
  user_id: number
  email: string
  name: string
  hostname: string | null
  stopped_at: IsoDate
  kept_until: IsoDate
  stored_bytes: number
  /** When its owner was last reminded of this date. */
  reminded_at: IsoDate | null
}

export interface BillingOverview {
  month_start: IsoDate
  /** Null until a month has closed since billing started. */
  last_month: BilledMonth | null
  accounts: AccountBilling[]
  past_date: PastDateApp[]
}

export interface ProductRelease {
  version: string
  /** Markdown. */
  notes: string
  available_at?: IsoDate | null
}

export interface OwnershipRecord {
  name: string
  value: string
}

export interface HostnameCheckResult {
  fqdn: string
  usable: boolean
  reason: string | null
  proxy?: string | null
  ownership_record?: OwnershipRecord | null
}

/**
 * One runtime variable as the API reports it.
 *
 * `value` is **absent** for a sensitive var — not masked, not null. A null
 * would be indistinguishable from the delete gesture, so a client that read a
 * deployment and submitted it back would wipe every secret it could not read.
 */
export interface VarEntry {
  value?: string
  sensitive: boolean
  updated_at: IsoDate
  updated_by: VarWriter
}

export interface VarWriter {
  id: number
  email?: string | null
}

/** One entry in a vars write. Omitting `value` leaves the var unchanged. */
export interface VarWrite {
  value?: string | null
  sensitive?: boolean
}

export interface Deployment {
  desired_template_id: number
  hostname: string | null
  user_id: number
  user_values_json?: Record<string, unknown> | null
  id: string
  created_at: IsoDate
  user: User
  desired_template: ProductTemplate
  applied_template?: ProductTemplate | null
  /** The owner's name for the deployment. */
  name: string
  /** The deployment's own; null where the product's applies. */
  description?: string | null
  icon_url?: string | null
  /** Top-level keys `.freepod.json` manages; read-only on the dashboard. */
  managed_fields?: string[]
  namespace: string
  status?: DeploymentStatus
  generation?: number
  last_error?: string | null
  last_reconcile_at?: IsoDate | null
  /**
   * The deployment's desired runtime configuration. Present only on a
   * single-deployment read: the listing omits it (`undefined`), which is not
   * the same as a deployment having none (`{}`).
   */
  vars?: Record<string, VarEntry> | null
  /** Whether a rollout would change the running pod's environment. */
  pending?: boolean | null
  applied_release?: DeploymentRelease | null
  /** Sign in with Freepod as the serving release has it; null before anything serves. */
  auth?: DeploymentAuth | null
  power: DeploymentPower
  /** What a token issued now would carry; empty when it does not act on its owner's behalf. */
  api_scopes: string[]
  /** Each kind of storage that the app has, in the order disk, database, objects. */
  storage?: DeploymentStorage[]
}

export type StorageKind = 'disk' | 'database' | 'objects'

/** One kind of storage of an app; null for what was never measured. */
export interface DeploymentStorage {
  kind: StorageKind
  used_bytes: number | null
  limit_bytes: number
  /** How full it is; a disk is full a little below its limit. */
  percent: number | null
  /** The highest limit that the owner can choose. */
  max_bytes: number
  measured_at: IsoDate | null
}

/** The limits to change; what is left out stays. */
export interface StorageLimits {
  disk_limit_bytes?: number
  database_limit_bytes?: number
  object_limit_bytes?: number
}

export type PowerState = 'running' | 'stopped'

/** Desired and applied differ while a stop or start is in progress. */
export interface DeploymentPower {
  desired: PowerState
  applied: PowerState
  /** Why the desired power is `stopped`; null while it is `running`. */
  reason?: 'manual' | 'payment' | 'maintenance' | null
  /** When nothing pays for it: the day a new free allowance starts it again, or... */
  starts_again_at?: IsoDate | null
  /** ...the day its owner, who had stopped it, can start it again, or... */
  can_start_at?: IsoDate | null
  /** ...the last day it is kept. */
  kept_until?: IsoDate | null
}

export interface DeploymentAuth {
  enabled: boolean
  protocol: string
  access: 'anyone' | 'listed'
  /** People on the access list; null unless `access` is `listed`. */
  listed_count?: number | null
}

export interface AccessEntry {
  id: string
  email: string
  /** Set once someone has signed in with the entry. */
  name?: string | null
  created_at: IsoDate
  bound_at?: IsoDate | null
}

export interface AccessList {
  enabled: boolean
  protocol: string
  access: 'anyone' | 'listed'
  owner_email: string
  limit: number
  entries: AccessEntry[]
}

/** The subset of a release this UI reads. */
export interface DeploymentRelease {
  id: string
  number: number
  build_id?: string | null
}

export interface DeploymentCreateResponse {
  deployment: Deployment
}

/**
 * A deployment's SFTP connection details, as the platform reports them.
 *
 * `account_has_ssh_key` is the owner's, not the reader's. It is false when the
 * account has registered no key, in which case these details are correct and
 * cannot be used until one is — by far the likeliest reason a connection
 * fails, and the thing the panel has to say first.
 */
export interface SftpCredentials {
  host: string
  port: number
  username: string
  auth_method: string
  account_has_ssh_key: boolean
}

/**
 * A deployment's database, as the platform reports it.
 *
 * Components only: there is no composed connection URL, and `host`/`port` are
 * the in-cluster pooler's, which no browser can reach. The UI deliberately
 * renders neither — see DatabaseFields.
 *
 * `password` is null with `password_withheld` true for a reader who is not the
 * owner, which is what keeps "withheld" distinguishable from "absent".
 * `size_bytes`/`measured_at` are null on a database never measured, which is
 * not the same as one measured at zero.
 */
export interface DeploymentDatabase {
  host: string
  port: number
  database: string
  role: string
  password: string | null
  password_withheld: boolean
  quota_state: 'ok' | 'warned' | 'readonly' | 'blocked'
  allowance_bytes: number
  size_bytes: number | null
  measured_at: string | null
}

/**
 * An SSH public key registered on an account. Never carries private key
 * material: none is ever stored or transmitted.
 */
export interface SshKey {
  /** `SHA256:...`, as `ssh-keygen -lf` reports it. Identifies the key. */
  fingerprint: string
  key_type: string
  bits: number
  label: string | null
  /** Normalized `<type> <blob>`; the comment lives in `label` instead. */
  public_key: string
  /** The scopes of the credential that added the key: `*` for the account's
   * owner, otherwise a space-separated list. */
  scopes: string
  /** `deployment:<id>` for a key a delegate added; null for the owner's own. */
  delegate: string | null
  created_at: IsoDate
}

/** A deployment that acts on its owner's behalf, and the deployments it reaches. */
export interface Delegate {
  deployment_id: string
  deployments: string[]
}

export interface Delegations {
  delegates: Delegate[]
}

/** A connection from the account to a git host. */
export interface GitConnection {
  provider: 'github'
  host: string
  account_id: string
  login: string
  connected_at: IsoDate
  /** When the connection lapses unless it is used before then; every use renews it. */
  expires_at: IsoDate | null
}

/** Where to send the browser to authorize the GitHub App, or to install it. */
export interface GitHubConnectStart {
  authorize_url: string
  install_url: string
}

/** A GitHub account or organization the Freepod app is installed on. */
export interface GitHubInstallation {
  id: number
  account: string
  account_type: 'User' | 'Organization'
  repository_selection: 'all' | 'selected'
  html_url: string
}

export type UsageBucket = 'hour' | 'day' | 'week' | 'month'
export type UsageDimension = 'product' | 'deployment' | 'metric'

/**
 * Usage over a period as a table: `columns` names each position in `rows`.
 * Always `window_start` first and `cost` last; the dimension columns and
 * `value` appear only for what was grouped. Quantities and costs are exact,
 * unrounded decimal strings. `window_start` is naive UTC.
 */
export interface UsageReport {
  /** Null when the report spans every account. */
  user_id: number | null
  start: IsoDate
  end: IsoDate
  bucket: UsageBucket
  currency: string
  /** End of the newest measured window; nothing after it is known yet. */
  recorded_through: IsoDate | null
  columns: string[]
  rows: (string | number | null)[][]
}

export interface UsageQuery {
  start: Date
  end: Date
  bucket: UsageBucket
  groupBy: UsageDimension[]
  /** Only this deployment. */
  deploymentId?: string
}

export type FeedbackTopic = 'bug' | 'idea' | 'other'
export type FeedbackState = 'open' | 'resolved' | 'all'

export interface FeedbackSubmission {
  topic: FeedbackTopic
  message: string
  page: string
  userAgent?: string
  viewport?: string
  uiBuild?: string
  diagnostics?: unknown[]
  screenshot?: Blob | null
}

export interface FeedbackSummary {
  id: number
  created_at: string
  user_id: number
  email: string
  topic: FeedbackTopic
  excerpt: string
  page: string
  has_screenshot: boolean
  read: boolean
  resolved: boolean
}

export interface FeedbackList {
  items: FeedbackSummary[]
  total: number
  unread: number
}

export interface FeedbackDiagnostic {
  at?: string
  kind?: string
  message?: string
  source?: string
  method?: string
  path?: string
  status?: number
}

export interface Feedback {
  id: number
  created_at: string
  user_id: number
  email: string
  topic: FeedbackTopic
  message: string
  page: string
  user_agent: string | null
  viewport: string | null
  ui_build: string | null
  api_build: string | null
  diagnostics: FeedbackDiagnostic[]
  has_screenshot: boolean
  screenshot_width: number | null
  screenshot_height: number | null
  read_at: string | null
  resolved_at: string | null
  resolved_by: number | null
  resolved_by_email: string | null
}

export interface UnsubscribeState {
  /** When these emails are sent, completing "We email you ...". */
  description: string
  unsubscribed: boolean
}
