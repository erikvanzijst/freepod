import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Billing, Deployment, DeploymentPower } from '../../api/types'
import { BillingNotice } from './BillingNotice'

const getBillingMock = vi.fn()
vi.mock('../../api/endpoints', () => ({ getBilling: () => getBillingMock() }))

const billing = (more: Partial<Billing>) => ({
  month_end: '2027-02-01T00:00:00',
  allowance_cents: 10000,
  allowance_left_cents: 1880,
  credit_left_cents: 195,
  runs: 'all',
  nearly_used: null,
  ...more,
})
const app = (name: string, power: Partial<DeploymentPower>, more: Partial<Deployment> = {}) =>
  ({
    id: name,
    name,
    hostname: `${name.toLowerCase()}.example.test`,
    status: 'ready',
    power: { desired: 'stopped', applied: 'stopped', reason: 'payment', ...power },
    ...more,
  }) as Deployment
const kept = (name: string, kept_until = '2027-03-03') => app(name, { kept_until })
const waiting = (name: string) => app(name, { starts_again_at: '2027-02-01' })

async function show(b: Partial<Billing>, deployments: Deployment[], path = '/') {
  getBillingMock.mockResolvedValue(billing(b))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  await client.prefetchQuery({ queryKey: ['billing', 1], queryFn: () => getBillingMock() })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <BillingNotice userId={1} deployments={deployments} />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}
const notice = () => screen.getByRole('region')

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'], now: new Date('2027-01-20T12:00:00Z') })
})
afterEach(() => {
  vi.useRealTimers()
})

describe('BillingNotice', () => {
  it.each([
    [[kept('Immich')], 'Immich has stopped for now, and your data is safe. It becomes eligible for deletion on March 3, 2027. Would you like to keep it? Let us know.'],
    [[kept('Immich'), kept('Nextcloud')], 'Immich and Nextcloud have stopped for now, and your data is safe. They become eligible for deletion on March 3, 2027. Would you like to keep them? Let us know.'],
    [[kept('Immich', '2027-03-09'), kept('Nextcloud')], 'Nextcloud and Immich have stopped for now, and your data is safe. The first becomes eligible for deletion on March 3, 2027. Would you like to keep them? Let us know.'],
    [['A', 'B', 'C', 'D', 'E', 'F', 'G'].map((n) => kept(n)), '7 apps have stopped for now, and your data is safe. They become eligible for deletion on March 3, 2027. Would you like to keep them? Let us know.'],
  ])('names the apps that need credit', async (apps, text) => {
    await show({ runs: 'covered', nearly_used: 'allowance' }, [...apps, waiting('Wiki')])
    expect(screen.getAllByRole('region')).toHaveLength(1)
    expect(notice()).toHaveAccessibleName('Your credit is used up')
    expect(notice()).toHaveTextContent(text)
    const href = screen.getByRole('link', { name: 'Contact support' }).getAttribute('href')
    expect(href).toMatch(/^mailto:/)
    for (const { name } of apps) expect(decodeURIComponent(href!)).toContain(name)
  })

  it.each([
    [[kept('Immich'), kept('Nextcloud')], 'Immich and Nextcloud are stopped. We kept them until March 3, 2027, and they can now be deleted. Would you like to keep them? Let us know.'],
    [[kept('Immich'), kept('Later', '2027-03-10')], 'Immich is stopped. We kept it until March 3, 2027, and it can now be deleted. Would you like to keep it? Let us know.'],
    [[kept('Immich', '2027-03-09'), kept('Nextcloud')], 'Nextcloud and Immich are stopped. We kept them until at least March 3, 2027, and they can now be deleted.'],
  ])('says so past the date, and no longer that the data is safe', async (apps, text) => {
    vi.setSystemTime(new Date('2027-03-10T12:00:00Z'))
    await show({ runs: 'covered' }, apps)
    expect(notice()).toHaveTextContent(text)
    expect(notice()).not.toHaveTextContent('safe')
  })

  it('still keeps an app on its last day', async () => {
    vi.setSystemTime(new Date('2027-03-03T23:59:00Z'))
    await show({ runs: 'covered' }, [kept('Immich')])
    expect(notice()).toHaveTextContent('has stopped for now')
  })

  it('says until when the allowance is used up', async () => {
    await show({ runs: 'none' }, [app('Old', { can_start_at: '2027-02-01' }), waiting('Wiki'), waiting('Blog')])
    expect(notice()).toHaveAccessibleName("This month's free allowance is used up")
    expect(notice()).toHaveTextContent('Your apps have stopped until February 1, when you get a new allowance. Your data is safe.')
    expect(screen.getByRole('link', { name: 'View usage' })).toHaveAttribute('href', '/settings/usage')
  })

  it('warns that the credit is nearly used', async () => {
    const { unmount } = await show({ nearly_used: 'credit' }, [])
    expect(notice()).toHaveAccessibleName('Your credit is almost used up')
    expect(notice()).toHaveTextContent("You have €1.95 left. When it runs out, apps that your free allowance doesn't cover stop.")
    expect(screen.getByRole('link', { name: 'View billing' })).toHaveAttribute('href', '/settings/billing')
    unmount()
    await show({ nearly_used: 'credit' }, [], '/settings/billing')
    expect(notice()).toBeInTheDocument()
    expect(screen.queryByRole('link')).toBeNull()
  })

  it('warns that the allowance is nearly used', async () => {
    await show({ runs: 'covered', nearly_used: 'allowance' }, [])
    expect(notice()).toHaveAccessibleName("This month's free allowance is almost used up")
    expect(notice()).toHaveTextContent('You have €18.80 of your €100.00 allowance left. If it runs out, your apps stop until February 1. Your data is safe.')
  })

  it.each([
    ['nothing is stopped', 'all', app('Wiki', { desired: 'running', reason: null })],
    ['its owner stopped it', 'none', app('Wiki', { reason: 'manual' })],
    ['credit was just granted', 'all', kept('Immich')],
    ['a new month has started', 'covered', waiting('Wiki')],
    ['its owner had already stopped it', 'none', app('Wiki', { can_start_at: '2027-02-01' })],
    ['it is being deleted', 'none', app('Wiki', { kept_until: '2027-03-03' }, { status: 'deleting' })],
  ] as const)('shows nothing when %s', async (_when, runs, deployment) => {
    const { container } = await show({ runs }, [deployment])
    expect(container).toBeEmptyDOMElement()
  })
})
