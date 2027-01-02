import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { AccountBilling, BilledMonth, BillingOverview, PastDateApp } from '../../api/types'
import { AdminBillingPanel } from './AdminBillingPanel'

const getBillingOverviewMock = vi.fn()
const grantCreditMock = vi.fn()
const deleteDeploymentMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  getBillingOverview: () => getBillingOverviewMock(),
  deleteDeployment: (...args: unknown[]) => deleteDeploymentMock(...args),
  grantCredit: (...args: unknown[]) => grantCreditMock(...args),
}))

const account = (user_id: number, email: string, more: Partial<AccountBilling> = {}): AccountBilling => ({
  user_id,
  email,
  running: 0,
  stopped: 0,
  used_cents: 0,
  credit_left_cents: 0,
  ...more,
})
const accounts = [
  account(1, 'alex@example.com', { running: 1, stopped: 2, used_cents: 58 }),
  account(2, 'noor@example.com', { running: 1, used_cents: 250, credit_left_cents: 410 }),
  account(3, 'jo@example.com'),
]
const january: BilledMonth = {
  period_end: '2027-02-01T00:00:00',
  bills: 18,
  missing: 0,
  behind: [],
  used_cents: 123450,
  allowance_cents: 123000,
  credit_cents: 100,
  not_charged_cents: 350,
  not_charged_accounts: 4,
}
const overview = (last_month: BilledMonth | null = january, list = accounts): BillingOverview => ({
  month_start: '2027-02-01T00:00:00',
  last_month,
  accounts: list,
  past_date: [],
})

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <AdminBillingPanel />
    </QueryClientProvider>,
  )
}

const emails = () =>
  screen.getAllByRole('row').slice(1).map((row) => row.querySelector('[data-field="email"]')?.textContent)
const row = (email: string) => screen.getByText(email).closest('[role="row"]') as HTMLElement

beforeEach(() => {
  getBillingOverviewMock.mockReset().mockResolvedValue(overview())
  grantCreditMock.mockReset().mockResolvedValue({ credit_left_cents: 910 })
})

describe('AdminBillingPanel', () => {
  it('shows the last month and every account, the highest usage first', async () => {
    renderPanel()
    const month = await screen.findByRole('region', { name: 'Bills for January' })
    for (const text of ['18', '€1,234.50', '€1,230.00', '€1.00', '€3.50', '4 accounts']) {
      expect(within(month).getByText(text)).toBeInTheDocument()
    }
    expect(screen.queryByRole('alert')).toBeNull()

    await screen.findByText('alex@example.com')
    expect(emails()).toEqual(['noor@example.com', 'alex@example.com', 'jo@example.com'])
    expect(row('alex@example.com')).toHaveTextContent('1 running, 2 stopped')
    expect(row('noor@example.com')).toHaveTextContent('€2.50€4.10')
    expect(screen.getByText('Used in February')).toBeInTheDocument()
  })

  it('says which usage bills wait for', async () => {
    const behind = [
      { usage: 'database usage', recorded_through: '2027-01-31T17:00:00' },
      { usage: 'build usage', recorded_through: null },
    ]
    getBillingOverviewMock.mockResolvedValue(overview({ ...january, missing: 20, behind: behind.slice(0, 1) }))
    renderPanel()
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "January can't be billed yet: database usage is behind, recorded up to January 31, 17:00 UTC. 20 accounts are waiting.",
    )
  })

  it('leaves the time out when only builds are behind', async () => {
    const behind = [{ usage: 'build usage', recorded_through: null }]
    getBillingOverviewMock.mockResolvedValue(overview({ ...january, missing: 1, behind }))
    renderPanel()
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "January can't be billed yet: build usage is behind. 1 account is waiting.",
    )
  })

  it('says how many bills are left when nothing is behind', async () => {
    getBillingOverviewMock.mockResolvedValue(overview({ ...january, missing: 20 }))
    renderPanel()
    expect(await screen.findByRole('alert')).toHaveTextContent('20 bills for January are still to be made.')
  })

  it('has no last month before one has closed', async () => {
    getBillingOverviewMock.mockResolvedValue(overview(null))
    renderPanel()
    expect(await screen.findByText('alex@example.com')).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: /Bills for/ })).toBeNull()
  })

  it('searches by email', async () => {
    renderPanel()
    await screen.findByText('alex@example.com')
    fireEvent.change(screen.getByPlaceholderText('Search by email'), { target: { value: 'NOOR' } })
    await waitFor(() => expect(emails()).toEqual(['noor@example.com']))
  })

  it('grants credit and shows the new balance', async () => {
    renderPanel()
    await screen.findByText('noor@example.com')
    fireEvent.click(within(row('noor@example.com')).getByRole('button', { name: 'Grant credit' }))
    const dialog = await screen.findByRole('dialog')
    expect(dialog).toHaveTextContent('Grant credit to noor@example.com')
    expect(dialog).toHaveTextContent('They now have €4.10, and get an email about the new credit.')
    const grant = () => within(dialog).getByRole('button', { name: /^Grant/ })

    expect(grant()).toBeDisabled()
    fireEvent.change(within(dialog).getByLabelText('Amount'), { target: { value: '5.00' } })
    expect(grant()).toBeDisabled()
    fireEvent.change(within(dialog).getByLabelText('Reason'), { target: { value: ' Sorry ' } })
    expect(grant()).toHaveTextContent('Grant €5.00')
    fireEvent.change(within(dialog).getByLabelText('Amount'), { target: { value: '0' } })
    expect(grant()).toBeDisabled()
    fireEvent.change(within(dialog).getByLabelText('Amount'), { target: { value: '5' } })

    getBillingOverviewMock.mockResolvedValue(overview(january, [{ ...accounts[1], credit_left_cents: 910 }]))
    fireEvent.click(grant())

    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(grantCreditMock).toHaveBeenCalledWith(2, { amount_cents: 500, reason: 'Sorry' })
    expect(row('noor@example.com')).toHaveTextContent('€9.10')
  })

  it('keeps the dialog open when granting fails', async () => {
    grantCreditMock.mockRejectedValue(new Error('No connection'))
    renderPanel()
    await screen.findByText('jo@example.com')
    fireEvent.click(within(row('jo@example.com')).getByRole('button', { name: 'Grant credit' }))
    fireEvent.change(await screen.findByLabelText('Amount'), { target: { value: '5' } })
    fireEvent.change(screen.getByLabelText('Reason'), { target: { value: 'Sorry' } })
    fireEvent.click(screen.getByRole('button', { name: 'Grant €5.00' }))
    expect(await screen.findByText('No connection')).toBeInTheDocument()
  })
})

describe('AdminBillingPanel, apps kept past their date', () => {
  const late = (name: string, more: Partial<PastDateApp> = {}): PastDateApp => ({
    deployment_id: name.toLowerCase(),
    user_id: 2,
    email: 'noor@example.com',
    name,
    hostname: `${name.toLowerCase()}.example.test`,
    stopped_at: '2027-01-02T14:20:00',
    kept_until: '2027-03-03',
    stored_bytes: 3 * 1024 ** 3,
    reminded_at: '2027-03-02T10:20:00',
    ...more,
  })
  const section = () => screen.findByRole('region', { name: 'Kept past their date' })

  it('has no list without such apps', async () => {
    renderPanel()
    await screen.findByText('alex@example.com')
    expect(screen.queryByRole('region', { name: 'Kept past their date' })).toBeNull()
  })

  it('lists them, and who was not reminded', async () => {
    getBillingOverviewMock.mockResolvedValue({ ...overview(), past_date: [late('Immich'), late('Wiki', { reminded_at: null })] })
    renderPanel()
    const [, immich, wiki] = await within(await section()).findAllByRole('row')
    expect(immich).toHaveTextContent('Immichimmich.example.testnoor@example.comMarch 3, 20273 GBMarch 2, 2027Delete')
    expect(wiki).toHaveTextContent('Not reminded')
  })

  it('deletes one after confirmation', async () => {
    getBillingOverviewMock.mockResolvedValue({ ...overview(), past_date: [late('Immich')] })
    deleteDeploymentMock.mockReset().mockResolvedValue(null)
    renderPanel()
    fireEvent.click(await within(await section()).findByRole('button', { name: 'Delete' }))
    const dialog = await screen.findByRole('dialog')
    expect(dialog).toHaveTextContent('It belongs to noor@example.com.')
    const confirm = within(dialog).getByRole('button', { name: 'Delete' })
    expect(confirm).toBeDisabled()
    fireEvent.change(within(dialog).getByRole('textbox'), { target: { value: 'immich.example.test' } })
    getBillingOverviewMock.mockResolvedValue(overview())
    fireEvent.click(confirm)
    await waitFor(() => expect(deleteDeploymentMock).toHaveBeenCalledWith(2, 'immich'))
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Kept past their date' })).toBeNull())
  })

  it('says why deleting failed', async () => {
    getBillingOverviewMock.mockResolvedValue({ ...overview(), past_date: [late('Immich', { hostname: null })] })
    deleteDeploymentMock.mockReset().mockRejectedValue(new Error('It is busy'))
    renderPanel()
    fireEvent.click(await within(await section()).findByRole('button', { name: 'Delete' }))
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Delete' }))
    expect(await within(await section()).findByRole('alert')).toHaveTextContent('It is busy')
  })
})
