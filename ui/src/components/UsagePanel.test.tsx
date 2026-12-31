import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { expect, it, vi } from 'vitest'
import { UsagePanel } from './UsagePanel'

vi.mock('../api/endpoints', () => ({
  getUsage: () => new Promise(() => {}),
  getUsageCsv: vi.fn(),
  listDeployments: () => Promise.resolve([]),
}))
vi.mock('../state/AuthContext', () => ({ useAuth: () => ({ user: { id: 7 } }) }))

it('refers to Billing for what people pay', () => {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <UsagePanel />
      </MemoryRouter>
    </QueryClientProvider>,
  )
  expect(screen.getByText(/allowance and credit aren't taken off here/)).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Billing' })).toHaveAttribute('href', '/settings/billing')
})
