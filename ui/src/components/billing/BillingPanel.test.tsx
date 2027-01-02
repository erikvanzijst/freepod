import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { Bill, BillLine, Billing } from '../../api/types'
import { BillingPanel } from './BillingPanel'

const getBillingMock = vi.fn()
const listBillsMock = vi.fn()
const listDeploymentsMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  getBilling: (...args: unknown[]) => getBillingMock(...args),
  listBills: (...args: unknown[]) => listBillsMock(...args),
  listDeployments: (...args: unknown[]) => listDeploymentsMock(...args),
}))

vi.mock('../../state/AuthContext', () => ({ useAuth: () => ({ user: { id: 7, email: 'alex@example.com' } }) }))

const app = (id: string, name: string, cents: number, hostname: string | null = `${name.toLowerCase()}.example.test`): BillLine => ({
  description: name,
  hostname,
  deployment_id: id,
  net_cents: cents,
})
const other = (description: string, cents: number): BillLine => ({
  description,
  hostname: null,
  deployment_id: null,
  net_cents: cents,
})

const billing = (more: Partial<Billing> = {}): Billing => ({
  month_start: '2027-01-01T00:00:00',
  month_end: '2027-02-01T00:00:00',
  lines: [app('d1', 'Immich', 389), app('gone', 'Wiki', 72), other('Free allowance', -461)],
  net_cents: 0,
  allowance_cents: 10000,
  allowance_left_cents: 9539,
  allowance_covers_all: true,
  credit_left_cents: 0,
  recorded_through: '2027-01-12T10:00:00',
  runs: 'all',
  nearly_used: null,
  apps: 2,
  max_apps: 3,
  ...more,
})

const bill = (period_end: string, lines: BillLine[]): Bill => ({ period_end, lines, net_cents: 0 })

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <BillingPanel />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const section = (name: string) => screen.findByRole('region', { name })

beforeEach(() => {
  getBillingMock.mockReset().mockResolvedValue(billing())
  listBillsMock.mockReset().mockResolvedValue([])
  listDeploymentsMock.mockReset().mockResolvedValue([{ id: 'd1' }, { id: 'd3' }])
})

describe('BillingPanel, this month', () => {
  it('lists what the apps cost and what pays for it', async () => {
    renderPanel()
    const month = await section('January so far')
    await within(month).findByRole('link', { name: 'Immich' })

    const lines = within(month).getAllByRole('listitem').map((li) => li.textContent)
    expect(lines).toEqual(['Immichimmich.example.test€3.89', 'Wiki (deleted)wiki.example.test€0.72', 'Free allowance−€4.61'])
    expect(within(month).getByText('To pay so far').parentElement).toHaveTextContent('€0.00')
    expect(within(month).getByRole('link', { name: 'Usage per day' })).toHaveAttribute('href', '/settings/usage')
    expect(within(month).queryByText(/don't charge/)).toBeNull()
  })

  it('links only apps that still exist', async () => {
    getBillingMock.mockResolvedValue(
      billing({ lines: [app('d1', 'Immich', 389), app('d3', 'No & address', 5, null), app('gone', 'Wiki', 72)] }),
    )
    renderPanel()

    expect(await screen.findByRole('link', { name: 'Immich' })).toHaveAttribute('href', '/?search=immich.example.test')
    expect(screen.getByRole('link', { name: 'No & address' })).toHaveAttribute('href', '/?search=No%20%26%20address')
    expect(screen.queryByRole('link', { name: 'Wiki' })).toBeNull()
    expect(screen.getAllByText('(deleted)')).toHaveLength(1)
  })

  it('neither links nor marks apps when the list of them cannot be loaded', async () => {
    listDeploymentsMock.mockRejectedValue(new Error('down'))
    renderPanel()
    const month = await section('January so far')
    await waitFor(() => expect(listDeploymentsMock).toHaveBeenCalled())
    await act(async () => {})

    expect(within(month).getByText('Wiki')).toBeInTheDocument()
    expect(within(month).queryByRole('link', { name: 'Immich' })).toBeNull()
    expect(screen.queryByText('(deleted)')).toBeNull()
  })

  it('says so when nothing is used yet', async () => {
    getBillingMock.mockResolvedValue(billing({ lines: [], allowance_left_cents: 10000 }))
    renderPanel()
    expect(await screen.findByText("Your apps haven't used anything yet this month.")).toBeInTheDocument()
    expect(screen.queryByText('To pay so far')).toBeNull()
  })

  it('explains what is not charged', async () => {
    getBillingMock.mockResolvedValue(billing({ lines: [app('d1', 'Immich', 389), other('Not charged', -389)] }))
    renderPanel()
    expect(await screen.findByText("We don't charge you for what your allowance and credit don't cover.")).toBeInTheDocument()
  })

  it('says so when it cannot be loaded', async () => {
    getBillingMock.mockRejectedValue(new Error('down'))
    renderPanel()
    expect(await screen.findByRole('alert')).toHaveTextContent("Your billing couldn't be loaded")
  })
})

describe('BillingPanel, what is left', () => {
  it('shows the allowance alone without credit', async () => {
    renderPanel()
    const left = await section('Free allowance')
    expect(left).toHaveTextContent('€95.39 left')
    expect(left).toHaveTextContent('€100.00 every month, for all your apps. The next is on February 1.')
    expect(left).toHaveTextContent('Freepod is free for now.')
    expect(left).not.toHaveTextContent(/credit/i)
  })

  it('says when the allowance is only for apps people build themselves', async () => {
    getBillingMock.mockResolvedValue(billing({ allowance_covers_all: false }))
    renderPanel()
    expect(await section('Free allowance')).toHaveTextContent('for the apps you build yourself.')
  })

  it.each([
    ['left', { credit_left_cents: 410 }, '€4.10 left'],
    ['used up this month', { lines: [app('d1', 'Immich', 389), other('Credit', -389)] }, '€0.00 left'],
  ])('shows credit that is %s', async (_case, more, text) => {
    getBillingMock.mockResolvedValue(billing(more))
    renderPanel()
    const credit = await section('Allowance and credit')
    expect(within(credit).getByText('Credit').parentElement).toHaveTextContent(text)
    expect(credit).toHaveTextContent("What you don't use stays yours next month.")
  })
})

describe('BillingPanel, bills', () => {
  it('says when the first one comes', async () => {
    renderPanel()
    expect(await screen.findByText(/Your first bill comes on February 1\. We email it/)).toBeInTheDocument()
  })

  it('opens one bill at a time', async () => {
    listBillsMock.mockResolvedValue([
      bill('2027-02-01T00:00:00', [app('d1', 'Photos', 11), app('gone', 'Matrix', 10), other('Free allowance', -21)]),
      bill('2027-01-01T00:00:00', [app('d1', 'Older', 11), other('Free allowance', -11)]),
    ])
    renderPanel()
    const january = await screen.findByRole('button', { name: /January 2027/ })
    const december = screen.getByRole('button', { name: /December 2026/ })
    expect(january).toHaveTextContent('Nothing to pay€0.00')

    fireEvent.click(january)
    expect(await screen.findByRole('link', { name: 'Photos' })).toBeInTheDocument()
    expect(screen.getByText('Matrix').parentElement).toHaveTextContent('Matrix (deleted)')
    expect(screen.getByText('To pay').parentElement).toHaveTextContent('€0.00')

    fireEvent.click(december)
    expect(await screen.findByText('Older')).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByText('Photos')).toBeNull())
  })
})
