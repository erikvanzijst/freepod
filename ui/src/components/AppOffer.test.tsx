import { act, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AppOffer } from './AppOffer'

const getProductListingMock = vi.fn()
const getBillingMock = vi.fn()

vi.mock('../api/endpoints', () => ({
  getProductListing: (...args: unknown[]) => getProductListingMock(...args),
  getBilling: (...args: unknown[]) => getBillingMock(...args),
}))

const features = [{ title: 'Passkeys', body: 'Sign in.', icon: 'key' }, { title: 'Autofill', body: 'Fill in.', icon: 'edit' }]
const listing = (more = {}) => ({ features, typical_cost_cents: 100, free_allowance: true, ...more })
const billing = (credit: number, left = 10000) => ({ allowance_cents: 10000, allowance_left_cents: left, credit_left_cents: credit, lines: [] })

function renderOffer() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <AppOffer product={{ id: 3, name: 'PhotoPrism' }} userId={1} />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  getProductListingMock.mockReset().mockResolvedValue(listing())
  getBillingMock.mockReset().mockResolvedValue(billing(0))
})

describe('AppOffer', () => {
  it.each([
    [true, 1, 'Freepod is free for now: your allowance of €100.00 a month pays for it.'],
    [true, 0, 'Your credit of €9.58 pays for it.'],
    [false, 1, 'Your credit of €9.58 pays for it.'],
  ])('says what pays for it (covered: %s, allowance left: %i)', async (free_allowance, left, sentence) => {
    getProductListingMock.mockResolvedValue(listing({ free_allowance }))
    getBillingMock.mockResolvedValue(billing(958, left))
    renderOffer()

    expect(await screen.findByText(`That's a typical month. ${sentence}`)).toBeInTheDocument()
    expect(screen.getByText('About €1/mo')).toBeInTheDocument()
    expect(screen.getByRole('list', { name: 'Features' })).toHaveTextContent('PasskeysAutofill')
  })

  it('shows no amount without a typical cost', async () => {
    getProductListingMock.mockResolvedValue(listing({ typical_cost_cents: null }))
    renderOffer()
    expect(await screen.findByText(/^Freepod is free for now: your allowance/)).toBeInTheDocument()
    expect(screen.queryByText(/typical month|\/mo/)).toBeNull()
  })

  it('leaves out features that the listing does not have', async () => {
    getProductListingMock.mockResolvedValue(listing({ features: [] }))
    renderOffer()
    expect(await screen.findByText('About €1/mo')).toBeInTheDocument()
    expect(screen.queryByRole('list')).toBeNull()
  })

  it('leaves out what pays for it when billing cannot be loaded', async () => {
    getBillingMock.mockRejectedValue(new Error('down'))
    renderOffer()
    expect(await screen.findByText("That's a typical month.")).toBeInTheDocument()
  })

  it('shows nothing when the listing cannot be loaded', async () => {
    getProductListingMock.mockRejectedValue(new Error('down'))
    const { container } = renderOffer()
    await waitFor(() => expect(getProductListingMock).toHaveBeenCalled())
    await act(async () => {})
    expect(container).toBeEmptyDOMElement()
  })
})
