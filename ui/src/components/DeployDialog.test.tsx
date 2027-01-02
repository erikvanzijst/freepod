import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { DeployDialog } from './DeployDialog'
import type { Deployment, Product, ProductTemplate } from '../api/types'
import { ApiError } from '../api/client'

const listTemplatesMock = vi.fn()
const getProductListingMock = vi.fn()
const getBillingMock = vi.fn()
const createDeploymentMock = vi.fn()
const updateDeploymentMock = vi.fn()
const getDeploymentMock = vi.fn()
const checkHostnameMock = vi.fn()
const getMyHandleMock = vi.fn()
// The account's domain; unset keeps the hostname field in custom mode.
const handleMock = vi.hoisted(() => ({ suffix: undefined as string | undefined }))
// Default: user has NOT accepted the Terms -> checkbox is shown. Individual
// tests override to simulate an already-accepted user.
const NOT_ACCEPTED = { version: null, accepted_at: null, current_version: '2026-07-01' }
const ACCEPTED = { version: '2026-07-01', accepted_at: '2026-07-01T00:00:00Z', current_version: '2026-07-01' }
const getTosAcceptanceMock = vi.fn().mockResolvedValue(NOT_ACCEPTED)
const recordTosAcceptanceMock = vi.fn().mockResolvedValue({ version: '2026-07-01', accepted_at: '2026-07-01T00:00:00Z' })

vi.mock('../api/endpoints', () => ({
  listTemplates: (...args: unknown[]) => listTemplatesMock(...args),
  getProductListing: (...args: unknown[]) => getProductListingMock(...args),
  getBilling: (...args: unknown[]) => getBillingMock(...args),
  createDeployment: (...args: unknown[]) => createDeploymentMock(...args),
  updateDeployment: (...args: unknown[]) => updateDeploymentMock(...args),
  getDeployment: (...args: unknown[]) => getDeploymentMock(...args),
  checkHostname: (...args: unknown[]) => checkHostnameMock(...args),
  getMyHandle: (...args: unknown[]) => getMyHandleMock(...args),
  getCnameTarget: vi.fn().mockResolvedValue(''),
  getTosAcceptance: (...args: unknown[]) => getTosAcceptanceMock(...args),
  recordTosAcceptance: (...args: unknown[]) => recordTosAcceptanceMock(...args),
}))

const billing = (more = {}) => ({
  month_end: '2027-02-01T00:00:00',
  allowance_cents: 10000,
  allowance_left_cents: 10000,
  credit_left_cents: 0,
  lines: [],
  runs: 'covered',
  apps: 1,
  max_apps: 50,
  ...more,
})

function renderWithQuery(ui: React.ReactNode) {
  const client = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  })
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>)
}

const helloWorld: Product = {
  id: 1,
  name: 'Hello World',
  description: 'The obligatory hello world',
  template_id: 10,
  icon_url: null,
  visibility: 'public',
  curated: false,
  created_at: '2026-01-01T00:00:00Z',
}

const helloTemplate = {
  id: 10,
  product_id: 1,
  chart_ref: 'oci://registry/hello',
  chart_version: '0.1.0',
  system_values_json: null,
  values_schema_json: {
    $schema: 'https://json-schema.org/draft/2020-12/schema',
    type: 'object',
    properties: {
      hostname: {
        title: 'hostname',
        type: 'string',
        minLength: 1,
      },
    },
    required: ['hostname'],
    additionalProperties: false,
  },
  created_at: '2026-01-01T00:00:00Z',
}

vi.mock('./handle/useMyHandle', () => ({
  useMyHandle: () => ({
    data: handleMock.suffix ? { handle: 'erik', suffix: handleMock.suffix, domain: 'freepod.app' } : undefined,
    isSuccess: true,
  }),
}))

// The hostname check is debounced; on fake timers waitFor runs that clock
// itself, so no test depends on how fast the machine is.
beforeEach(() => {
  vi.useFakeTimers()
  getTosAcceptanceMock.mockResolvedValue(NOT_ACCEPTED)
  getProductListingMock.mockReset().mockResolvedValue({ features: [], free_allowance: true })
  getBillingMock.mockReset().mockResolvedValue(billing())
})
afterEach(() => {
  vi.useRealTimers()
  handleMock.suffix = undefined
})

describe('DeployDialog', () => {
  it('introduces the product with its tagline, never the long description', async () => {
    listTemplatesMock.mockResolvedValue([helloTemplate])
    getMyHandleMock.mockResolvedValue({ handle: 'erik', suffix: '-erik.freepod.app', domain: 'freepod.app' })

    renderWithQuery(
      <DeployDialog product={{ ...helloWorld, tagline: 'Says hello.' }} userId={1} onClose={vi.fn()} />,
    )

    expect(screen.getByText('Hello World')).toBeInTheDocument()
    expect(screen.getByText('Says hello.')).toBeInTheDocument()
    expect(screen.queryByText('The obligatory hello world')).toBeNull()
  })

  it('shows no subtitle for a product without a tagline', async () => {
    listTemplatesMock.mockResolvedValue([helloTemplate])
    getMyHandleMock.mockResolvedValue({ handle: 'erik', suffix: '-erik.freepod.app', domain: 'freepod.app' })

    renderWithQuery(<DeployDialog product={helloWorld} userId={1} onClose={vi.fn()} />)

    expect(screen.getByText('Hello World')).toBeInTheDocument()
    expect(screen.queryByText('The obligatory hello world')).toBeNull()
  })

  it('lists what the app offers, on an install only', async () => {
    listTemplatesMock.mockResolvedValue([helloTemplate])
    getProductListingMock.mockResolvedValue({ features: [{ title: 'Greetings', body: 'Says hello.', icon: 'chat' }] })

    renderWithQuery(<DeployDialog product={helloWorld} userId={1} onClose={vi.fn()} />)

    const features = await screen.findByRole('list', { name: 'Features' })
    expect(features).toHaveTextContent('Greetings')
    expect(features).not.toHaveTextContent('Says hello.')
  })

  it('shows no feature list for an app that lists none', async () => {
    listTemplatesMock.mockResolvedValue([helloTemplate])

    renderWithQuery(<DeployDialog product={helloWorld} userId={1} onClose={vi.fn()} />)

    await waitFor(() => expect(getProductListingMock).toHaveBeenCalled())
    expect(await screen.findByText('App settings:')).toBeInTheDocument()
    expect(screen.queryByRole('list', { name: 'Features' })).toBeNull()
  })

  it.each([
    [true, { apps: 50, runs: 'all' }, 'You have 50 apps', "That's the most an account can have. Remove one to add another, or contact support if you need more."],
    [false, {}, 'You have no credit left', "Hello World needs credit to run. Contact support if you'd like to use it."],
    [true, { runs: 'none' }, "This month's free allowance is used up", 'You can add Hello World from February 1.'],
  ])('says why an app cannot be added (covered: %s, %o)', async (free_allowance, more, title, text) => {
    listTemplatesMock.mockResolvedValue([helloTemplate])
    getProductListingMock.mockResolvedValue({ features: [], typical_cost_cents: 100, free_allowance })
    getBillingMock.mockResolvedValue(billing(more))

    renderWithQuery(<DeployDialog product={helloWorld} userId={1} onClose={vi.fn()} />)

    expect(await screen.findByRole('region', { name: title })).toHaveTextContent(text)
    expect(screen.getByText("That's a typical month.")).toBeInTheDocument()
    expect(screen.queryByText('App settings:')).toBeNull()
    expect(screen.queryByRole('checkbox')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Launch' })).toBeNull()
    expect(screen.getByRole('button', { name: 'Close' })).toBeInTheDocument()
  })

  it.each([
    ['there is no maximum', () => getBillingMock.mockResolvedValue(billing({ runs: 'all', apps: 90, max_apps: null }))],
    ['billing cannot be loaded', () => getBillingMock.mockRejectedValue(new Error('down'))],
  ])('can be launched when %s', async (_when, mock) => {
    listTemplatesMock.mockResolvedValue([helloTemplate])
    mock()
    renderWithQuery(<DeployDialog product={helloWorld} userId={1} onClose={vi.fn()} />)
    await waitFor(() => expect(getBillingMock).toHaveBeenCalled())
    expect(await screen.findByText('App settings:')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Launch' })).toBeInTheDocument()
  })

  it('prefills the hostname with the app name', async () => {
    handleMock.suffix = '-erik.freepod.app'
    listTemplatesMock.mockResolvedValue([helloTemplate])
    checkHostnameMock.mockResolvedValue({ fqdn: 'hello-world-erik.freepod.app', usable: true, reason: null })

    renderWithQuery(<DeployDialog product={helloWorld} userId={1} onClose={vi.fn()} />)

    await waitFor(() => {
      expect(screen.getByRole('textbox', { name: /hostname/i })).toHaveValue('hello-world')
    })
  })

  it('shows Cancel and disabled Launch buttons', async () => {
    listTemplatesMock.mockResolvedValue([helloTemplate])
    getMyHandleMock.mockResolvedValue({ handle: 'erik', suffix: '-erik.freepod.app', domain: 'freepod.app' })

    renderWithQuery(
      <DeployDialog product={helloWorld} userId={1} onClose={vi.fn()} />,
    )

    expect(screen.getByRole('button', { name: 'Cancel' })).toBeEnabled()
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Launch' })).toBeDisabled()
    })
  })

  it('calls onClose when Cancel is clicked', async () => {
    listTemplatesMock.mockResolvedValue([helloTemplate])
    getMyHandleMock.mockResolvedValue({ handle: 'erik', suffix: '-erik.freepod.app', domain: 'freepod.app' })
    const onClose = vi.fn()

    renderWithQuery(
      <DeployDialog product={helloWorld} userId={1} onClose={onClose} />,
    )

    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(onClose).toHaveBeenCalled()
  })

  it('shows warning when product has no template', async () => {
    const noTemplate: Product = { ...helloWorld, template_id: null }
    listTemplatesMock.mockResolvedValue([])
    getMyHandleMock.mockResolvedValue({ handle: 'erik', suffix: '-erik.freepod.app', domain: 'freepod.app' })

    renderWithQuery(
      <DeployDialog product={noTemplate} userId={1} onClose={vi.fn()} />,
    )

    await waitFor(() => {
      expect(screen.getByText('This product has no template configured yet.')).toBeInTheDocument()
    })
  })

  it('enables Launch when hostname is valid and submits deployment', async () => {
    listTemplatesMock.mockResolvedValue([helloTemplate])
    getMyHandleMock.mockResolvedValue({ handle: 'erik', suffix: '-erik.freepod.app', domain: 'freepod.app' })
    checkHostnameMock.mockResolvedValue({ fqdn: 'test.example.com', usable: true, reason: null })
    createDeploymentMock.mockResolvedValue({ deployment: { id: '1' } })
    const onClose = vi.fn()

    renderWithQuery(
      <DeployDialog product={helloWorld} userId={42} onClose={onClose} />,
    )

    // Wait for the template query to resolve and the form to render
    await waitFor(() => {
      expect(screen.getByText('App settings:')).toBeInTheDocument()
    })

    const hostnameInput = screen.getByRole('textbox', { name: /hostname/i })
    fireEvent.change(hostnameInput, { target: { value: 'test.example.com' } })

    // Launch stays disabled until the Terms of Service checkbox is checked.
    expect(screen.getByRole('button', { name: 'Launch' })).toBeDisabled()
    fireEvent.click(screen.getByRole('checkbox'))

    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Launch' })).toBeEnabled()
    })

    fireEvent.click(screen.getByRole('button', { name: 'Launch' }))

    // First launch records ToS acceptance (with the displayed version) before
    // creating the deployment; the create payload carries no ToS field.
    await waitFor(() => {
      expect(recordTosAcceptanceMock).toHaveBeenCalledWith('2026-11-16')
    })
    await waitFor(() => {
      expect(createDeploymentMock).toHaveBeenCalledWith(42, {
        desired_template_id: 10,
        user_values_json: { hostname: 'test.example.com' },
      })
    })

    await waitFor(() => {
      expect(onClose).toHaveBeenCalled()
    })
  })

  it('already-accepted user sees no ToS checkbox and deploys without recording again', async () => {
    listTemplatesMock.mockResolvedValue([helloTemplate])
    getMyHandleMock.mockResolvedValue({ handle: 'erik', suffix: '-erik.freepod.app', domain: 'freepod.app' })
    checkHostnameMock.mockResolvedValue({ fqdn: 'accepted.example.com', usable: true, reason: null })
    createDeploymentMock.mockResolvedValue({ deployment: { id: '1' } })
    // This user already accepted the current Terms.
    getTosAcceptanceMock.mockResolvedValue(ACCEPTED)
    recordTosAcceptanceMock.mockClear()
    const onClose = vi.fn()

    renderWithQuery(
      <DeployDialog product={helloWorld} userId={7} onClose={onClose} />,
    )

    await waitFor(() => {
      expect(screen.getByText('App settings:')).toBeInTheDocument()
    })

    // No agreement checkbox is shown once the user has accepted.
    await waitFor(() => {
      expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
    })

    const hostnameInput = screen.getByRole('textbox', { name: /hostname/i })
    fireEvent.change(hostnameInput, { target: { value: 'accepted.example.com' } })

    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Launch' })).toBeEnabled()
    })
    fireEvent.click(screen.getByRole('button', { name: 'Launch' }))

    await waitFor(() => {
      expect(createDeploymentMock).toHaveBeenCalledWith(7, {
        desired_template_id: 10,
        user_values_json: { hostname: 'accepted.example.com' },
      })
    })
    // No acceptance recorded — the user had already accepted.
    expect(recordTosAcceptanceMock).not.toHaveBeenCalled()
  })

  it('shows error alert on deployment failure', async () => {
    listTemplatesMock.mockResolvedValue([helloTemplate])
    getMyHandleMock.mockResolvedValue({ handle: 'erik', suffix: '-erik.freepod.app', domain: 'freepod.app' })
    checkHostnameMock.mockResolvedValue({ fqdn: 'test.example.com', usable: true, reason: null })
    createDeploymentMock.mockRejectedValue(new Error('Server error'))

    renderWithQuery(
      <DeployDialog product={helloWorld} userId={1} onClose={vi.fn()} />,
    )

    await waitFor(() => {
      expect(screen.getByText('App settings:')).toBeInTheDocument()
    })

    const hostnameInput = screen.getByRole('textbox', { name: /hostname/i })
    fireEvent.change(hostnameInput, { target: { value: 'test.example.com' } })
    fireEvent.click(screen.getByRole('checkbox'))

    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Launch' })).toBeEnabled()
    })

    fireEvent.click(screen.getByRole('button', { name: 'Launch' }))

    await waitFor(() => {
      expect(screen.getByText('Server error')).toBeInTheDocument()
    })
  })

  it('opening and closing the ToS modal preserves the entered hostname', async () => {
    listTemplatesMock.mockResolvedValue([helloTemplate])
    getMyHandleMock.mockResolvedValue({ handle: 'erik', suffix: '-erik.freepod.app', domain: 'freepod.app' })
    checkHostnameMock.mockResolvedValue({ fqdn: 'keep.example.com', usable: true, reason: null })

    renderWithQuery(<DeployDialog product={helloWorld} userId={1} onClose={vi.fn()} />)

    await waitFor(() => {
      expect(screen.getByText('App settings:')).toBeInTheDocument()
    })

    const hostnameInput = screen.getByRole('textbox', { name: /hostname/i })
    fireEvent.change(hostnameInput, { target: { value: 'keep.example.com' } })

    // Open the ToS document from the agreement text.
    fireEvent.click(screen.getByRole('button', { name: 'Terms of Service' }))
    await waitFor(() => {
      expect(screen.getByText(/Effective date:/i)).toBeInTheDocument()
    })

    // Close it and confirm the deploy form kept the hostname. The background
    // dialog is aria-hidden while the modal is open and during its close
    // transition, so retry until the field is reachable again.
    fireEvent.click(screen.getByRole('button', { name: 'Close' }))
    await waitFor(() => {
      expect(screen.getByRole('textbox', { name: /hostname/i })).toHaveValue('keep.example.com')
    })
  })

  it('edit mode uses deployment template, not product canonical template', async () => {
    getTosAcceptanceMock.mockResolvedValue(ACCEPTED)
    // The deployment was created with template 5, but the product's canonical
    // template has since moved to 10. The edit dialog must use template 5.
    const oldTemplate: ProductTemplate = {
      id: 5,
      product_id: 1,
      chart_ref: 'oci://registry/hello',
      chart_version: '0.0.9',
      system_values_json: null,
      values_schema_json: {
        $schema: 'https://json-schema.org/draft/2020-12/schema',
        type: 'object',
        properties: {
          hostname: {
            title: 'hostname',
            type: 'string',
            minLength: 1,
          },
        },
        required: ['hostname'],
        additionalProperties: false,
      },
      created_at: '2025-12-01T00:00:00Z',
      product: helloWorld,
    }

    const deployment: Deployment = {
      id: '00000000-0000-0000-0000-00000000002a',
      user_id: 1,
      desired_template_id: 5,
      name: 'hello-world-abc123',
      namespace: 'test-example-123456789',
      hostname: 'edit-test.example.com',
      user_values_json: { hostname: 'edit-test.example.com' },
      desired_template: oldTemplate,
      status: 'ready',
      power: { desired: 'running', applied: 'running' },
      api_scopes: [],
      generation: 1,
      created_at: '2026-01-15T00:00:00Z',
      user: { id: 1, email: 'test@example.com', is_admin: false, created_at: '2026-01-01T00:00:00Z' },
    }

    getMyHandleMock.mockResolvedValue({ handle: 'erik', suffix: '-erik.freepod.app', domain: 'freepod.app' })
    checkHostnameMock.mockResolvedValue({ fqdn: 'edit-test.example.com', usable: true, reason: null })
    listTemplatesMock.mockClear()
    updateDeploymentMock.mockResolvedValue({ id: 42 })
    const onClose = vi.fn()

    renderWithQuery(
      <DeployDialog product={helloWorld} userId={1} onClose={onClose} deployment={deployment} />,
    )

    // The form should render using the deployment's template schema
    await waitFor(() => {
      expect(screen.getByText('App settings:')).toBeInTheDocument()
    })

    // Hostname should be pre-populated from deployment.user_values_json
    expect(screen.getByRole('textbox', { name: /hostname/i })).toHaveValue('edit-test.example.com')

    // Button should say "Update" not "Launch"
    const updateBtn = screen.getByRole('button', { name: 'Update' })
    await waitFor(() => expect(updateBtn).toBeEnabled())
    expect(checkHostnameMock).toHaveBeenCalledWith('edit-test.example.com', deployment.id)

    fireEvent.click(updateBtn)

    // Must send deployment's template ID (5), NOT the product's canonical (10)
    await waitFor(() => {
      expect(updateDeploymentMock).toHaveBeenCalledWith(1, '00000000-0000-0000-0000-00000000002a', {
        desired_template_id: 5,
        user_values_json: { hostname: 'edit-test.example.com' },
      })
    })

    // Should NOT have fetched templates (not needed in edit mode)
    expect(listTemplatesMock).not.toHaveBeenCalled()
  })

  it('edit mode asks for terms that changed since they were accepted, and records them first', async () => {
    getTosAcceptanceMock.mockResolvedValue({ ...ACCEPTED, version: '2026-01-01' })
    const template: ProductTemplate = {
      id: 5,
      product_id: 1,
      chart_ref: 'oci://registry/hello',
      chart_version: '0.0.9',
      system_values_json: null,
      values_schema_json: {
        type: 'object',
        properties: { hostname: { title: 'hostname', type: 'string', minLength: 1 } },
        required: ['hostname'],
        additionalProperties: false,
      },
      created_at: '2025-12-01T00:00:00Z',
      product: helloWorld,
    }
    const deployment: Deployment = {
      id: '00000000-0000-0000-0000-00000000002b',
      user_id: 1,
      desired_template_id: 5,
      name: 'hello-world-tos',
      namespace: 'test-example-tos',
      hostname: 'tos-test.example.com',
      user_values_json: { hostname: 'tos-test.example.com' },
      desired_template: template,
      status: 'ready',
      power: { desired: 'running', applied: 'running' },
      api_scopes: [],
      generation: 1,
      created_at: '2026-01-15T00:00:00Z',
      user: { id: 1, email: 'test@example.com', is_admin: false, created_at: '2026-01-01T00:00:00Z' },
    }
    getMyHandleMock.mockResolvedValue({ handle: 'erik', suffix: '-erik.freepod.app', domain: 'freepod.app' })
    checkHostnameMock.mockResolvedValue({ fqdn: 'tos-test.example.com', usable: true, reason: null })
    recordTosAcceptanceMock.mockClear()
    updateDeploymentMock.mockClear()
    updateDeploymentMock.mockResolvedValue({ id: 43 })

    renderWithQuery(
      <DeployDialog product={helloWorld} userId={1} onClose={vi.fn()} deployment={deployment} />,
    )

    expect(await screen.findByText(/terms have changed since you accepted them/)).toBeInTheDocument()
    const updateBtn = screen.getByRole('button', { name: 'Update' })
    expect(updateBtn).toBeDisabled()

    fireEvent.click(screen.getByRole('checkbox'))
    await waitFor(() => expect(updateBtn).toBeEnabled())
    fireEvent.click(updateBtn)

    await waitFor(() => expect(updateDeploymentMock).toHaveBeenCalled())
    expect(recordTosAcceptanceMock).toHaveBeenCalled()
    expect(recordTosAcceptanceMock.mock.invocationCallOrder[0]).toBeLessThan(
      updateDeploymentMock.mock.invocationCallOrder[0],
    )
  })

  it('edit mode names the field an immutable_value refusal is about', async () => {
    getTosAcceptanceMock.mockResolvedValue(ACCEPTED)
    const template: ProductTemplate = {
      id: 7,
      product_id: 1,
      chart_ref: 'oci://registry/nextcloud',
      chart_version: '1.0.0',
      system_values_json: null,
      values_schema_json: {
        type: 'object',
        additionalProperties: false,
        properties: {
          auth: {
            type: 'object',
            properties: {
              enabled: { type: 'boolean', title: 'Sign in with Freepod', default: false, 'x-caelus-immutable': true },
            },
          },
        },
      },
      created_at: '2026-01-01T00:00:00Z',
      product: helloWorld,
    }
    const deployment: Deployment = {
      id: '00000000-0000-0000-0000-00000000002b',
      user_id: 1,
      desired_template_id: 7,
      name: 'nextcloud-abc123',
      namespace: 'test-example-123456789',
      hostname: null,
      user_values_json: { auth: { enabled: false } },
      desired_template: template,
      status: 'ready',
      power: { desired: 'running', applied: 'running' },
      api_scopes: [],
      generation: 1,
      created_at: '2026-01-15T00:00:00Z',
      user: { id: 1, email: 'test@example.com', is_admin: false, created_at: '2026-01-01T00:00:00Z' },
    }
    updateDeploymentMock.mockRejectedValue(
      new ApiError("'auth.enabled' was chosen when this app was deployed and cannot be changed", 409, 'immutable_value'),
    )

    renderWithQuery(
      <DeployDialog product={helloWorld} userId={1} onClose={vi.fn()} deployment={deployment} />,
    )
    const updateBtn = await screen.findByRole('button', { name: 'Update' })
    await waitFor(() => expect(updateBtn).toBeEnabled())
    fireEvent.click(updateBtn)

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Sign in with Freepod was chosen when this app was deployed and cannot be changed.',
    )
  })

  // A rejected var names its key, so it belongs beside the field it names --
  // not in the dialog-level alert, where the reader is told a property path
  // they cannot see failed a constraint they cannot read. The routing is in
  // DeployDialog's onError; the wording is UserValuesForm's.
  const varsProduct: Product = {
    ...helloWorld,
    id: 2,
    name: 'PhotoPrism',
    template_id: 200,
  }

  const varsTemplate = {
    id: 200,
    product_id: 2,
    chart_ref: 'oci://example/photoprism',
    chart_version: '0.1.2',
    chart_digest: null,
    system_values_json: {},
    created_at: '2026-01-01T00:00:00Z',
    values_schema_json: {
      type: 'object',
      additionalProperties: false,
      properties: {
        host: { type: 'string', title: 'Hostname', minLength: 1 },
        PHOTOPRISM_ADMIN_PASSWORD: {
          type: 'string',
          title: 'Password',
          minLength: 8,
          maxLength: 72,
          'x-caelus-target': 'runtime',
          'x-caelus-sensitive': true,
        },
      },
      required: ['host', 'PHOTOPRISM_ADMIN_PASSWORD'],
    },
  } as unknown as ProductTemplate

  it('puts a rejected var beside its field, not in the dialog alert', async () => {
    listTemplatesMock.mockResolvedValue([varsTemplate])
    getMyHandleMock.mockResolvedValue({
      handle: 'erik',
      suffix: '-erik.freepod.app',
      domain: 'freepod.app',
    })
    checkHostnameMock.mockResolvedValue({ fqdn: 'p.example.com', usable: true, reason: null })
    getTosAcceptanceMock.mockResolvedValue(ACCEPTED)
    createDeploymentMock.mockRejectedValue(
      new Error('vars.PHOTOPRISM_ADMIN_PASSWORD: failed constraint "minLength"'),
    )

    renderWithQuery(<DeployDialog product={varsProduct} userId={1} onClose={vi.fn()} />)

    await waitFor(() => {
      expect(screen.getByText('App settings:')).toBeInTheDocument()
    })

    fireEvent.change(screen.getByRole('textbox', { name: /hostname/i }), {
      target: { value: 'p.example.com' },
    })
    fireEvent.change(screen.getByLabelText(/password/i), { target: { value: 'abc' } })

    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Launch' })).toBeEnabled()
    })
    fireEvent.click(screen.getByRole('button', { name: 'Launch' }))

    // The constraint, restated against the schema, beneath the Password field.
    // getByText throws on a duplicate, so this also pins the single render.
    await waitFor(() => {
      expect(screen.getByText('Must be at least 8 characters')).toBeInTheDocument()
    })

    // And never the property path the server named.
    expect(
      screen.queryByText('vars.PHOTOPRISM_ADMIN_PASSWORD: failed constraint "minLength"'),
    ).not.toBeInTheDocument()
  })

  it('keeps Launch disabled until every required field holds a value', async () => {
    listTemplatesMock.mockResolvedValue([varsTemplate])
    getMyHandleMock.mockResolvedValue({
      handle: 'erik',
      suffix: '-erik.freepod.app',
      domain: 'freepod.app',
    })
    checkHostnameMock.mockResolvedValue({ fqdn: 'p.example.com', usable: true, reason: null })
    getTosAcceptanceMock.mockResolvedValue(ACCEPTED)

    renderWithQuery(<DeployDialog product={varsProduct} userId={1} onClose={vi.fn()} />)

    await waitFor(() => {
      expect(screen.getByText('App settings:')).toBeInTheDocument()
    })
    const hint = 'Fill in every field marked * to continue.'

    fireEvent.change(screen.getByRole('textbox', { name: /hostname/i }), {
      target: { value: 'p.example.com' },
    })
    const password = screen.getByLabelText(/password/i)
    fireEvent.change(password, { target: { value: 'long-enough' } })
    // Everything else Launch waits on -- hostname check, ToS -- is settled.
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Launch' })).toBeEnabled()
    })
    expect(screen.queryByText(hint)).not.toBeInTheDocument()

    // So emptying one required field is the only thing that disables it.
    fireEvent.change(password, { target: { value: '' } })
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Launch' })).toBeDisabled()
    })
    expect(screen.getByText(hint)).toBeInTheDocument()
  })
  it('edit mode leaves a stored var in a hidden field untouched', async () => {
    getTosAcceptanceMock.mockResolvedValue(ACCEPTED)
    const nextcloudTemplate: ProductTemplate = {
      id: 7,
      product_id: 1,
      chart_ref: 'oci://registry/nextcloud',
      chart_version: '1.0.0',
      system_values_json: null,
      values_schema_json: {
        $schema: 'https://json-schema.org/draft/2020-12/schema',
        type: 'object',
        additionalProperties: false,
        properties: {
          hostname: { title: 'hostname', type: 'string', minLength: 1 },
          auth: {
            type: 'object',
            properties: {
              enabled: { type: 'boolean', title: 'Sign in with Freepod', default: true },
            },
          },
          ADMIN_USER: { type: 'string', title: 'Admin user', 'x-caelus-target': 'runtime' },
          NEXTCLOUD_ADMIN_PASSWORD: {
            type: 'string',
            title: 'Admin password',
            'x-caelus-target': 'runtime',
            'x-caelus-sensitive': true,
          },
        },
        required: ['hostname'],
        if: {
          required: ['auth'],
          properties: {
            auth: { required: ['enabled'], properties: { enabled: { const: false } } },
          },
        },
        then: { required: ['ADMIN_USER', 'NEXTCLOUD_ADMIN_PASSWORD'] },
      },
      created_at: '2026-01-01T00:00:00Z',
      product: helloWorld,
    }
    const deployment: Deployment = {
      id: '00000000-0000-0000-0000-00000000007a',
      user_id: 1,
      desired_template_id: 7,
      name: 'nextcloud-abc123',
      namespace: 'test-example-123456789',
      hostname: 'cloud.example.com',
      user_values_json: { hostname: 'cloud.example.com', auth: { enabled: true } },
      desired_template: nextcloudTemplate,
      status: 'ready',
      power: { desired: 'running', applied: 'running' },
      api_scopes: [],
      generation: 1,
      created_at: '2026-01-15T00:00:00Z',
      user: { id: 1, email: 'test@example.com', is_admin: false, created_at: '2026-01-01T00:00:00Z' },
    }
    getMyHandleMock.mockResolvedValue({ handle: 'erik', suffix: '-erik.freepod.app', domain: 'freepod.app' })
    getDeploymentMock.mockResolvedValue({
      ...deployment,
      pending: false,
      vars: {
        ADMIN_USER: { value: 'admin', sensitive: false },
        NEXTCLOUD_ADMIN_PASSWORD: { sensitive: true },
      },
    })
    checkHostnameMock.mockResolvedValue({ fqdn: 'cloud.example.com', usable: true, reason: null })
    updateDeploymentMock.mockReset()
    updateDeploymentMock.mockResolvedValue({ id: deployment.id })

    renderWithQuery(
      <DeployDialog product={helloWorld} userId={1} onClose={vi.fn()} deployment={deployment} />,
    )

    await waitFor(() => expect(getDeploymentMock).toHaveBeenCalled())
    await waitFor(() => {
      expect(screen.getByRole('checkbox', { name: /sign in with freepod/i })).toBeChecked()
    })
    expect(screen.queryByLabelText(/admin user/i)).not.toBeInTheDocument()
    expect(screen.queryByLabelText(/admin password/i)).not.toBeInTheDocument()

    const update = screen.getByRole('button', { name: 'Update' })
    await waitFor(() => expect(update).toBeEnabled())
    fireEvent.click(update)

    // No vars at all: neither the stored values nor a deletion of them.
    await waitFor(() => {
      expect(updateDeploymentMock).toHaveBeenCalledWith(1, deployment.id, {
        desired_template_id: 7,
        user_values_json: { hostname: 'cloud.example.com', auth: { enabled: true } },
        vars: undefined,
      })
    })
  })
})
