import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../../../api/client'
import type { Deployment, DeploymentDatabase, DeploymentStorage, StorageKind } from '../../../api/types'
import { DeploymentRow } from '../DeploymentRow'

const GB = 1024 ** 3
const api = vi.hoisted(() => ({
  getDeploymentDatabase: vi.fn(),
  getDeploymentSftp: vi.fn(),
  getBilling: vi.fn(),
  setStorageLimits: vi.fn(),
  stopDeployment: vi.fn(),
  startDeployment: vi.fn(),
}))
vi.mock('../../../api/endpoints', () => api)

const MAX: Record<StorageKind, number> = { disk: 250, database: 10, objects: 100 }

/** One kind of storage, in GB. */
function kind(kind: StorageKind, used: number | null, limit: number, overrides: Partial<DeploymentStorage> = {}): DeploymentStorage {
  return {
    kind,
    used_bytes: used === null ? null : used * GB,
    limit_bytes: limit * GB,
    percent: used === null ? null : Math.round((100 * used) / limit),
    max_bytes: MAX[kind] * GB,
    measured_at: used === null ? null : '2027-01-01T00:00:00Z',
    ...overrides,
  }
}

function app(storage: DeploymentStorage[], overrides: Partial<Deployment> = {}): Deployment {
  return {
    id: 'd1',
    desired_template_id: 1,
    hostname: 'immich-alex.example.test',
    user_id: 1,
    created_at: '2026-08-01T00:00:00Z',
    user: { id: 1, email: 'o@example.com', is_admin: false, created_at: '2026-08-01T00:00:00Z' },
    desired_template: { id: 1, product: { id: 1, name: 'Immich', slug: 'immich' } } as Deployment['desired_template'],
    name: 'Immich',
    namespace: 'ns',
    status: 'ready',
    power: { desired: 'running', applied: 'running' },
    api_scopes: [],
    generation: 2,
    storage,
    ...overrides,
  }
}

let client: QueryClient

function renderRow(deployment: Deployment) {
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  client.setQueryData(['deployments', 1], [deployment])
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <DeploymentRow deployment={deployment} userId={1} deletePending={false} onEdit={vi.fn()} onDelete={vi.fn()} />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const row = () => screen.getByRole('button', { name: /Immich.*(Running|Stopped|Needs attention|Applying)/ })
const expand = () => fireEvent.click(row())

function openDialog(deployment: Deployment) {
  renderRow(deployment)
  if (row().getAttribute('aria-expanded') === 'false') expand()
  fireEvent.click(screen.getByRole('button', { name: 'Change limits' }))
  return screen.getByRole('dialog')
}

const type = (label: string, value: string) => fireEvent.change(screen.getByRole('textbox', { name: label }), { target: { value } })
const save = () => screen.getByRole('button', { name: 'Save' })

beforeEach(() => {
  for (const mock of Object.values(api)) mock.mockReset()
  api.getBilling.mockResolvedValue({ lines: [] })
  api.getDeploymentSftp.mockRejectedValue(new ApiError('none', 404))
  api.getDeploymentDatabase.mockRejectedValue(new ApiError('none', 404))
})

describe('Storage in a row', () => {
  it('stays collapsed and says nothing while there is room', () => {
    renderRow(app([kind('disk', 7.9, 10)]))
    expect(row()).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByText(/full/)).toBeNull()
    expand()
    expect(screen.getByText('7.9 of 10 GB')).toBeInTheDocument()
    expect(screen.getByRole('meter', { name: 'Disk' })).toHaveAttribute('aria-valuenow', '79')
  })

  it('starts expanded and names the fullest kind once it is nearly full', () => {
    renderRow(app([kind('disk', 8.1, 10), kind('database', 0.9, 1), kind('objects', 1, 10)]))
    expect(row()).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText('Database 90% full')).toBeInTheDocument()
    expect(screen.queryByText('Disk 81% full')).toBeNull()
    expect(screen.getAllByRole('meter').map((m) => m.getAttribute('aria-label'))).toEqual(['Disk', 'Database', 'Object storage'])
    expect(screen.queryByText(/still running/)).toBeNull()
  })

  it('explains a full disk, and never shows it below its limit', () => {
    renderRow(app([kind('disk', 9.73, 10, { percent: 100 })]))
    expect(screen.getByText('Disk full')).toBeInTheDocument()
    expect(screen.getByText('10 of 10 GB')).toBeInTheDocument()
    expect(
      screen.getByText(
        "Immich is still running, but it can't save anything new. Raise the limit to give it more room, or delete files you no longer need.",
      ),
    ).toBeInTheDocument()
  })

  it.each([
    ['stopped', { power: { desired: 'stopped', applied: 'stopped', reason: 'manual' } }],
    ['failed', { status: 'error' }],
  ] as const)("doesn't say that a %s app is running", (_, state) => {
    renderRow(app([kind('disk', 9.73, 10, { percent: 100 })], state as Partial<Deployment>))
    expect(screen.getByText(/^Immich can't save anything new\. Raise the limit/)).toBeInTheDocument()
  })

  it('points to support when a full database cannot grow', () => {
    renderRow(app([kind('database', 10, 10)]))
    expect(screen.getByText(/To make room, delete data you no longer need, or contact support\.$/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Change limits' })).toBeNull()
  })

  it('shows only the limit of what was never measured', () => {
    renderRow(app([kind('disk', null, 10)]))
    expand()
    expect(screen.getByText('10 GB')).toBeInTheDocument()
    expect(screen.queryByRole('meter')).toBeNull()
  })

  it('has no section for an app without storage', () => {
    renderRow(app([]))
    expand()
    expect(screen.queryByRole('region', { name: 'Storage' })).toBeNull()
  })

  it('disables the button while the app cannot be changed', () => {
    renderRow(app([kind('disk', 8.1, 10)], { status: 'provisioning' }))
    expect(screen.getByRole('button', { name: 'Change limits' })).toBeDisabled()
  })
})

describe('The dialog for storage limits', () => {
  it('sends only what changed, and the row follows', async () => {
    const before = app([kind('disk', 8.1, 10), kind('database', 0.3, 1)])
    const after = app([kind('disk', 8.1, 50), kind('database', 0.3, 1)])
    api.setStorageLimits.mockResolvedValue(after)
    openDialog(before)
    expect(screen.getByText('Uses 8.1 GB now. You can go up to 250 GB.')).toBeInTheDocument()
    expect(screen.getByText(/keeps running\. The extra room is there in a minute or two\. You can't lower a limit afterwards\./)).toBeInTheDocument()
    expect(save()).toBeDisabled()

    type('Disk', '50')
    fireEvent.click(save())
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(api.setStorageLimits).toHaveBeenCalledWith(1, 'd1', { disk_limit_bytes: 50 * GB })
    expect(client.getQueryData(['deployments', 1])).toEqual([after])
  })

  it.each([
    ['5', "It's 10 GB now, and can't be lowered."],
    ['251', 'You can go up to 250 GB.'],
    ['12.5', 'Enter a whole number of GB.'],
    ['', 'Enter a whole number of GB.'],
  ])('refuses %j', (value, reason) => {
    openDialog(app([kind('disk', 8.1, 10)]))
    type('Disk', value)
    expect(screen.getByText(reason)).toBeInTheDocument()
    expect(save()).toBeDisabled()
  })

  it('leaves a limit alone that is not a whole number', async () => {
    api.setStorageLimits.mockResolvedValue(app([]))
    openDialog(app([kind('disk', 1, 10.5), kind('database', null, 1)]))
    expect(screen.getByRole('textbox', { name: 'Disk' })).toHaveValue('10.5')
    expect(screen.getByText('You can go up to 10 GB.')).toBeInTheDocument()
    type('Database', '2')
    fireEvent.click(save())
    await waitFor(() => expect(api.setStorageLimits).toHaveBeenCalledWith(1, 'd1', { database_limit_bytes: 2 * GB }))
  })

  it('says when a stopped app gets the room', () => {
    openDialog(app([kind('disk', 1, 10)], { power: { desired: 'stopped', applied: 'stopped', reason: 'manual' } }))
    expect(screen.getByText(/The extra room is there when you start Immich\. You can't lower/)).toBeInTheDocument()
  })

  it.each([
    [new ApiError('busy', 409), /busy with another change/],
    [new ApiError('no', 422, 'limit_too_high'), /Couldn't change the limits/],
    [new Error('offline'), /Couldn't change the limits/],
  ])('stays open with the reason and the value after %s', async (error, reason) => {
    api.setStorageLimits.mockRejectedValue(error)
    openDialog(app([kind('disk', 8.1, 10)]))
    type('Disk', '50')
    fireEvent.click(save())
    expect(await screen.findByText(reason)).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: 'Disk' })).toHaveValue('50')
  })
})

describe('The database details', () => {
  const details = (quota_state: DeploymentDatabase['quota_state']): DeploymentDatabase => ({
    host: 'pooler.internal', port: 6432, database: 'dpl_0f2c', role: 'dpl_0f2c', password: null,
    password_withheld: true, quota_state, allowance_bytes: GB, size_bytes: GB, measured_at: '2027-01-01T00:00:00Z',
  })

  it.each(['readonly', 'blocked'] as const)('offer a higher limit for a %s database', async (state) => {
    api.getDeploymentDatabase.mockResolvedValue(details(state))
    renderRow(app([kind('database', 1, 1)]))
    fireEvent.click(await screen.findByRole('button', { name: 'Database' }))
    fireEvent.click(screen.getByRole('button', { name: 'Raise the limit' }))
    expect(await screen.findByText('Storage limits for Immich')).toBeInTheDocument()
  })

  it('offer nothing when the limit cannot be raised', async () => {
    api.getDeploymentDatabase.mockResolvedValue(details('readonly'))
    renderRow(app([kind('database', 10, 10)]))
    fireEvent.click(await screen.findByRole('button', { name: 'Database' }))
    expect(screen.queryByRole('button', { name: 'Raise the limit' })).toBeNull()
  })
})

it('the Stop dialog says that storage still counts', () => {
  renderRow(app([]))
  expand()
  fireEvent.click(screen.getByRole('button', { name: 'Stop' }))
  expect(screen.getByText(/Its storage still counts toward what it costs\./)).toBeInTheDocument()
})
