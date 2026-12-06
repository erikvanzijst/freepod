import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { LEGAL_DOCS } from '../content/legal'
import { TermsPanel } from './TermsPanel'

const CURRENT = LEGAL_DOCS.terms.version

const getTosAcceptanceMock = vi.fn()
const recordTosAcceptanceMock = vi.fn()

vi.mock('../api/endpoints', () => ({
  getTosAcceptance: (...args: unknown[]) => getTosAcceptanceMock(...args),
  recordTosAcceptance: (...args: unknown[]) => recordTosAcceptanceMock(...args),
}))

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <TermsPanel />
    </QueryClientProvider>,
  )
}

describe('TermsPanel', () => {
  beforeEach(() => {
    getTosAcceptanceMock.mockReset()
    recordTosAcceptanceMock.mockReset()
  })

  it('records the current version once the agreement is ticked', async () => {
    getTosAcceptanceMock.mockResolvedValue({ version: null, accepted_at: null, current_version: CURRENT })
    recordTosAcceptanceMock.mockResolvedValue({ version: CURRENT, accepted_at: '2026-12-06T15:12:00Z', current_version: CURRENT })
    renderPanel()

    const accept = await screen.findByRole('button', { name: 'Accept the terms' })
    expect(accept).toBeDisabled()

    fireEvent.click(screen.getByRole('checkbox'))
    fireEvent.click(accept)

    await waitFor(() => expect(recordTosAcceptanceMock).toHaveBeenCalledWith(CURRENT))
    expect(await screen.findByText(/You accepted the terms effective/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Accept the terms' })).not.toBeInTheDocument()
  })

  it('shows an acceptance of the current terms without asking again', async () => {
    getTosAcceptanceMock.mockResolvedValue({ version: CURRENT, accepted_at: '2026-08-01T10:00:00Z', current_version: CURRENT })
    renderPanel()

    expect(await screen.findByText(/You accepted the terms effective/)).toBeInTheDocument()
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
  })

  it('offers the current terms to an account that accepted older ones', async () => {
    getTosAcceptanceMock.mockResolvedValue({ version: '2020-01-01', accepted_at: '2020-01-02T10:00:00Z', current_version: CURRENT })
    renderPanel()

    expect(await screen.findByText(/have changed since you accepted/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Accept the terms' })).toBeInTheDocument()
  })
})
