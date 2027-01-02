import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi, beforeEach } from 'vitest'
import { ApiError } from '../../api/client'
import type { Deployment, DeploymentDatabase } from '../../api/types'
import { DeploymentRow } from './DeploymentRow'

const getDeploymentDatabaseMock = vi.fn()
const getDeploymentSftpMock = vi.fn()
const stopDeploymentMock = vi.fn()
const startDeploymentMock = vi.fn()
const getBillingMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  getDeploymentDatabase: (...args: unknown[]) => getDeploymentDatabaseMock(...args),
  getDeploymentSftp: (...args: unknown[]) => getDeploymentSftpMock(...args),
  stopDeployment: (...args: unknown[]) => stopDeploymentMock(...args),
  startDeployment: (...args: unknown[]) => startDeploymentMock(...args),
  getBilling: (...args: unknown[]) => getBillingMock(...args),
}))

const DETAILS: DeploymentDatabase = {
  host: 'pooler.internal',
  port: 6432,
  database: 'dpl_0f2c',
  role: 'dpl_0f2c',
  password: 'hunter2',
  password_withheld: false,
  quota_state: 'ok',
  allowance_bytes: 100 * 1024 ** 2,
  size_bytes: null,
  measured_at: null,
}

function deployment(status: Deployment['status']): Deployment {
  return {
    id: 'd1',
    desired_template_id: 1,
    hostname: 'app.example.test',
    user_id: 1,
    created_at: '2026-08-01T00:00:00Z',
    user: { id: 1, email: 'o@example.com', is_admin: false, created_at: '2026-08-01T00:00:00Z' },
    desired_template: { id: 1, product: { id: 1, name: 'Immich', slug: 'immich' } } as Deployment['desired_template'],
    name: 'app',
    namespace: 'ns',
    status,
    power: { desired: 'running', applied: 'running' },
    api_scopes: [],
    generation: 2,
  }
}

function renderRow(status: Deployment['status'], { expand = true } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const ui = (dep: Deployment) => (
    <QueryClientProvider client={client}>
      <DeploymentRow deployment={dep} userId={1} deletePending={false} onEdit={vi.fn()} onDelete={vi.fn()} />
    </QueryClientProvider>
  )
  const result = render(ui(deployment(status)))
  // The access actions live in the expanded row.
  if (expand) fireEvent.click(screen.getByRole('button', { expanded: false }))
  return { ...result, settle: () => result.rerender(ui(deployment('ready'))) }
}

beforeEach(() => {
  getDeploymentDatabaseMock.mockReset()
  getDeploymentSftpMock.mockReset()
  getBillingMock.mockReset().mockResolvedValue({ lines: [] })
  getDeploymentSftpMock.mockRejectedValue(new ApiError('no sftp', 404))
})

describe('DeploymentRow cost', () => {
  beforeEach(() => {
    getDeploymentDatabaseMock.mockRejectedValue(new ApiError('no database', 404))
  })

  it('shows what the app cost this month, in the row and in its details', async () => {
    getBillingMock.mockResolvedValue({
      lines: [
        { description: 'Other', deployment_id: 'd2', net_cents: 99 },
        { description: 'Immich', deployment_id: 'd1', net_cents: 58 },
      ],
    })
    renderRow('ready')

    expect((await screen.findAllByText('€0.58 this month')).length).toBeGreaterThan(0)
    expect(screen.getByText('Cost this month').parentElement).toHaveTextContent('€0.58')
    expect(getBillingMock).toHaveBeenCalledTimes(1)
  })

  it('shows €0.00 for an app without usage', async () => {
    renderRow('ready')
    expect((await screen.findAllByText('€0.00 this month')).length).toBeGreaterThan(0)
  })

  it('leaves the cost out when it cannot be loaded', async () => {
    getBillingMock.mockRejectedValue(new ApiError('down', 500))
    renderRow('ready')
    await waitFor(() => expect(getBillingMock).toHaveBeenCalled())
    await act(async () => {})

    expect(screen.queryByText(/this month/i)).toBeNull()
    expect(screen.getByRole('button', { name: 'Settings' })).toBeInTheDocument()
  })
})

describe('DeploymentRow access requests', () => {
  it('asks for nothing until the row is expanded', async () => {
    getDeploymentDatabaseMock.mockResolvedValue(DETAILS)
    renderRow('ready', { expand: false })
    await act(async () => {})

    expect(getDeploymentDatabaseMock).not.toHaveBeenCalled()
    expect(getDeploymentSftpMock).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { expanded: false }))

    expect(await screen.findByRole('button', { name: /database/i })).toBeInTheDocument()
    expect(getDeploymentDatabaseMock).toHaveBeenCalledTimes(1)
    expect(getDeploymentSftpMock).toHaveBeenCalledTimes(1)
  })
})

describe('DeploymentRow database action', () => {
  it('offers no Database action when the deployment has no database', async () => {
    getDeploymentDatabaseMock.mockRejectedValue(new ApiError('no database', 404))
    renderRow('ready')

    await waitFor(() => expect(getDeploymentDatabaseMock).toHaveBeenCalled())
    expect(screen.queryByRole('button', { name: /database/i })).not.toBeInTheDocument()
  })

  it('offers it once the details resolve', async () => {
    getDeploymentDatabaseMock.mockResolvedValue(DETAILS)
    renderRow('ready')

    expect(await screen.findByRole('button', { name: /database/i })).toBeInTheDocument()
  })

  it('picks the details up when a transitional deployment settles', async () => {
    // Provisioning: the database is not there yet, which is the deployment's
    // own state rather than a state of the database.
    getDeploymentDatabaseMock.mockRejectedValue(new ApiError('no database', 404))
    const { settle } = renderRow('provisioning')

    await waitFor(() => expect(getDeploymentDatabaseMock).toHaveBeenCalled())
    expect(screen.queryByRole('button', { name: /database/i })).not.toBeInTheDocument()

    getDeploymentDatabaseMock.mockResolvedValue(DETAILS)
    settle()

    expect(await screen.findByRole('button', { name: /database/i })).toBeInTheDocument()
  })
})

describe('DeploymentRow docs', () => {
  it("links to the app's page in the docs", async () => {
    getDeploymentDatabaseMock.mockRejectedValue(new ApiError('no database', 404))
    renderRow('ready')

    expect(screen.getByRole('link', { name: /docs/i })).toHaveAttribute('href', '/docs/apps/products/immich')
    await waitFor(() => expect(getDeploymentDatabaseMock).toHaveBeenCalled())
  })
})

describe('DeploymentRow sign-in', () => {
  function renderAuth(auth: Deployment['auth'], product = { id: 1, name: 'Immich', slug: 'immich' }) {
    getDeploymentDatabaseMock.mockRejectedValue(new ApiError('no database', 404))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const dep = { ...deployment('ready'), auth, desired_template: { id: 1, product } as Deployment['desired_template'] }
    render(
      <QueryClientProvider client={client}>
        <DeploymentRow deployment={dep} userId={1} deletePending={false} onEdit={vi.fn()} onDelete={vi.fn()} />
      </QueryClientProvider>,
    )
  }
  const expand = () => fireEvent.click(screen.getByRole('button', { expanded: false }))

  it('offers Share and counts the list when listed', async () => {
    renderAuth({ enabled: true, protocol: 'header', access: 'listed', listed_count: 3 })
    expect(screen.getByTestId('sign-in-summary')).toHaveTextContent('You and 3 people')
    expand()
    expect(screen.getByText('Who can sign in')).toBeInTheDocument()
    expect(screen.getAllByText('You and 3 people')).toHaveLength(2)
    expect(screen.getByRole('button', { name: 'Share' })).toBeInTheDocument()
    await waitFor(() => expect(getDeploymentDatabaseMock).toHaveBeenCalled())
  })

  it('says only you with an empty list, and one person in the singular', async () => {
    renderAuth({ enabled: true, protocol: 'header', access: 'listed', listed_count: 0 })
    expect(screen.getByTestId('sign-in-summary')).toHaveTextContent('Only you')
    await act(async () => {})
  })

  it('names the app that manages it when anyone may sign in', async () => {
    renderAuth({ enabled: true, protocol: 'oidc', access: 'anyone', listed_count: null })
    expect(screen.queryByTestId('sign-in-summary')).not.toBeInTheDocument()
    expand()
    expect(screen.getByText('Managed in Immich')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Managed in Immich' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Share' })).not.toBeInTheDocument()
    await waitFor(() => expect(getDeploymentDatabaseMock).toHaveBeenCalled())
  })

  it.each([null, { enabled: false, protocol: 'header', access: 'listed' as const, listed_count: 2 }])(
    'shows neither without Sign in with Freepod (%o)',
    async (auth) => {
      renderAuth(auth)
      expand()
      expect(screen.queryByText('Who can sign in')).not.toBeInTheDocument()
      expect(screen.queryByRole('button', { name: 'Share' })).not.toBeInTheDocument()
      await waitFor(() => expect(getDeploymentDatabaseMock).toHaveBeenCalled())
    },
  )

  it.each([
    { id: 2, name: 'App Studio', slug: 'appstudio' },
    { id: 3, name: 'Custom user app', slug: 'custom' },
  ])('offers the same Share action for $name', async (product) => {
    renderAuth({ enabled: true, protocol: 'header', access: 'listed', listed_count: 1 }, product)
    expect(screen.getByTestId('sign-in-summary')).toHaveTextContent('You and 1 person')
    expand()
    expect(screen.getByRole('button', { name: 'Share' })).toBeInTheDocument()
    await waitFor(() => expect(getDeploymentDatabaseMock).toHaveBeenCalled())
  })
})

describe('DeploymentRow API access', () => {
  function renderScopes(api_scopes: string[], product = { id: 2, name: 'App Studio', slug: 'appstudio' }) {
    getDeploymentDatabaseMock.mockRejectedValue(new ApiError('no database', 404))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const dep = { ...deployment('ready'), api_scopes, desired_template: { id: 1, product } as Deployment['desired_template'] }
    render(
      <MemoryRouter>
        <QueryClientProvider client={client}>
          <DeploymentRow deployment={dep} userId={1} deletePending={false} onEdit={vi.fn()} onDelete={vi.fn()} />
        </QueryClientProvider>
      </MemoryRouter>,
    )
    fireEvent.click(screen.getByRole('button', { expanded: false }))
  }

  it("offers a studio's API access page", async () => {
    renderScopes(['deployments:write', 'git:write'])
    expect(screen.getByRole('link', { name: 'API access' })).toHaveAttribute('href', '/settings/api-access/d1')
    await waitFor(() => expect(getDeploymentDatabaseMock).toHaveBeenCalled())
  })

  it('offers none for an app that does not act on your behalf', async () => {
    renderScopes([], { id: 3, name: 'Nextcloud', slug: 'nextcloud' })
    expect(screen.queryByRole('link', { name: 'API access' })).not.toBeInTheDocument()
    await waitFor(() => expect(getDeploymentDatabaseMock).toHaveBeenCalled())
  })
})

describe('DeploymentRow power actions', () => {
  function renderPower(power: Deployment['power']) {
    getDeploymentDatabaseMock.mockRejectedValue(new ApiError('no database', 404))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
    const dep = { ...deployment('ready'), power }
    render(
      <QueryClientProvider client={client}>
        <DeploymentRow deployment={dep} userId={1} deletePending={false} onEdit={vi.fn()} onDelete={vi.fn()} />
      </QueryClientProvider>,
    )
    fireEvent.click(screen.getByRole('button', { expanded: false }))
    return dep
  }

  beforeEach(() => {
    stopDeploymentMock.mockReset()
    startDeploymentMock.mockReset()
  })

  it('stops once the owner confirms', async () => {
    const dep = renderPower({ desired: 'running', applied: 'running' })
    stopDeploymentMock.mockResolvedValue({ ...dep, power: { desired: 'stopped', applied: 'running', reason: 'manual' } })
    fireEvent.click(screen.getByRole('button', { name: 'Stop' }))
    const dialog = await screen.findByRole('dialog')
    expect(dialog).toHaveTextContent('Its data is kept')
    expect(dialog).toHaveTextContent('app.example.test')
    fireEvent.click(screen.getByRole('button', { name: 'Stop app' }))
    await waitFor(() => expect(stopDeploymentMock).toHaveBeenCalledWith(1, 'd1'))
    expect(startDeploymentMock).not.toHaveBeenCalled()
  })

  it('requests nothing when the owner cancels', async () => {
    renderPower({ desired: 'running', applied: 'running' })
    fireEvent.click(screen.getByRole('button', { name: 'Stop' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(stopDeploymentMock).not.toHaveBeenCalled()
  })

  it('starts a stopped app without asking', async () => {
    const dep = renderPower({ desired: 'stopped', applied: 'stopped', reason: 'manual' })
    startDeploymentMock.mockResolvedValue({ ...dep, power: { desired: 'running', applied: 'stopped', reason: null } })
    expect(screen.queryByRole('button', { name: 'Stop' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Start' }))
    await waitFor(() => expect(startDeploymentMock).toHaveBeenCalledWith(1, 'd1'))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('shows a refusal in the row', async () => {
    renderPower({ desired: 'running', applied: 'running' })
    stopDeploymentMock.mockRejectedValue(new ApiError('A deployment job is already queued or running', 409))
    fireEvent.click(screen.getByRole('button', { name: 'Stop' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Stop app' }))
    expect(await screen.findByText(/busy with another change/)).toBeInTheDocument()
  })

  it('explains why nothing pays for an app, without opening for it', async () => {
    const invalidated = vi.fn()
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    client.invalidateQueries = invalidated
    const show = (dep: Deployment) => (
      <QueryClientProvider client={client}>
        <DeploymentRow deployment={dep} userId={1} deletePending={false} onEdit={vi.fn()} onDelete={vi.fn()} />
      </QueryClientProvider>
    )
    const power = { desired: 'stopped', applied: 'stopped' } as const
    const held = { ...deployment('ready'), power: { ...power, reason: 'payment' as const, kept_until: '2999-03-03' } }
    const { rerender } = render(show(held))
    expect(screen.getByText('Stopped, credit used up')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { expanded: false }))
    expect(screen.getByText(/eligible for deletion on March 3, 2999/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /^Email support/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Settings' })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'Remove app' })).toBeEnabled()
    expect(screen.queryByRole('button', { name: 'Start' })).toBeNull()

    startDeploymentMock.mockRejectedValue(new ApiError('no', 409, 'not_startable'))
    rerender(show({ ...deployment('ready'), power: { ...power, reason: 'manual' } }))
    fireEvent.click(screen.getByRole('button', { name: 'Start' }))
    expect(await screen.findByText("Nothing pays for this app right now, so it can't be started.")).toBeInTheDocument()
    expect(invalidated).toHaveBeenCalledWith({ queryKey: ['deployments'] })
  })
})
