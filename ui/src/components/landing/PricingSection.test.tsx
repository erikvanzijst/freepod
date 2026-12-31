import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { PricingSection } from './PricingSection'

const product = (id: number, name: string, typical_cost_cents: number | null) => ({
  id,
  name,
  slug: name.toLowerCase(),
  category: 'Photos',
  typical_cost_cents,
  visibility: 'public',
  curated: true,
  created_at: '2026-01-01T00:00:00Z',
})

vi.mock('../../api/endpoints', () => ({
  listProducts: () => Promise.resolve([product(1, 'Immich', 700), product(2, 'PhotoPrism', 450), product(3, 'Lemmy', null)]),
}))

// jsdom has no IntersectionObserver; Reveal uses one to animate the section in.
vi.stubGlobal(
  'IntersectionObserver',
  class {
    observe() {}
    unobserve() {}
    disconnect() {}
  },
)

describe('PricingSection', () => {
  it("shows each app's typical cost, or that it is billed by usage", async () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <PricingSection onSignup={() => {}} />
        </MemoryRouter>
      </QueryClientProvider>,
    )

    expect(await screen.findByRole('link', { name: /Immich/ })).toHaveTextContent('about €7/mo')
    expect(screen.getByRole('link', { name: /PhotoPrism/ })).toHaveTextContent('about €4.50/mo')
    expect(screen.getByRole('link', { name: /Lemmy/ })).toHaveTextContent('Billed by usage')
    expect(screen.queryByText('Free')).toBeNull()
  })
})
