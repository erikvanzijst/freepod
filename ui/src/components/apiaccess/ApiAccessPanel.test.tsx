import { render, screen, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiAccessPanel } from './ApiAccessPanel'
import { BLOG_ID, STUDIO_ID, WEDDING_ID, blog, makeDeployment, nextcloud, studio, studioKey, wedding } from './testFixtures'

const listDeploymentsMock = vi.fn()
const listDelegationsMock = vi.fn()
const listSshKeysMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  listDeployments: (...args: unknown[]) => listDeploymentsMock(...args),
  listDelegations: (...args: unknown[]) => listDelegationsMock(...args),
  listSshKeys: (...args: unknown[]) => listSshKeysMock(...args),
}))

vi.mock('../../state/AuthContext', () => ({
  useAuth: () => ({ user: { id: 7, email: 'alex@example.com', is_admin: false, created_at: '2026-01-01T00:00:00Z' } }),
}))

const EXPLANATION = /Some apps, like App Studio, need limited ability to act on your behalf/

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <MemoryRouter>
      <QueryClientProvider client={client}>
        <ApiAccessPanel />
      </QueryClientProvider>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  listDeploymentsMock.mockReset().mockResolvedValue([studio, nextcloud, blog, wedding])
  listDelegationsMock.mockReset().mockResolvedValue({ delegates: [{ deployment_id: STUDIO_ID, deployments: [BLOG_ID, WEDDING_ID] }] })
  listSshKeysMock.mockReset().mockResolvedValue([studioKey])
})

describe('ApiAccessPanel', () => {
  it('lists the studio, not the Nextcloud, linked to its page', async () => {
    renderPanel()
    const row = await screen.findByRole('link', { name: /My Studio/ })
    expect(row).toHaveAttribute('href', `/settings/api-access/${STUDIO_ID}`)
    expect(row).toHaveTextContent('App Studio · added Dec 1, 2026')
    expect(row).toHaveTextContent('Manages apps · Uses your GitHub')
    expect(within(row).getByText('2 apps')).toBeInTheDocument()
    expect(within(row).getByText('1 SSH key')).toBeInTheDocument()
    expect(screen.queryByText('cloud')).not.toBeInTheDocument()
    expect(screen.getByText(EXPLANATION)).toBeInTheDocument()
  })

  it('says a new studio has no apps yet, and shows no key count without keys', async () => {
    listDelegationsMock.mockResolvedValue({ delegates: [{ deployment_id: STUDIO_ID, deployments: [] }] })
    listSshKeysMock.mockResolvedValue([])
    renderPanel()
    const row = await screen.findByRole('link', { name: /My Studio/ })
    expect(within(row).getByText('No apps yet')).toBeInTheDocument()
    expect(within(row).queryByText(/SSH key/)).not.toBeInTheDocument()
  })

  it('summarizes a read-only grant', async () => {
    const reader = makeDeployment({ id: STUDIO_ID, name: 'Reader', api_scopes: ['deployments:read', 'git:read'] })
    listDeploymentsMock.mockResolvedValue([reader])
    renderPanel()
    expect(await screen.findByText('Sees apps · Reads your GitHub')).toBeInTheDocument()
  })

  it('leaves out a studio that delegations does not return, being deleted or whose deletion failed', async () => {
    listDeploymentsMock.mockResolvedValue([{ ...studio, status: 'error' }, nextcloud])
    listDelegationsMock.mockResolvedValue({ delegates: [] })
    renderPanel()
    expect(await screen.findByText(EXPLANATION)).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /My Studio/ })).not.toBeInTheDocument()
  })

  it('lists oldest first', async () => {
    const second = { ...studio, id: 'second', name: 'Lab Studio', created_at: '2026-12-06T10:00:00Z' }
    listDeploymentsMock.mockResolvedValue([second, studio])
    listDelegationsMock.mockResolvedValue({
      delegates: [
        { deployment_id: 'second', deployments: [] },
        { deployment_id: STUDIO_ID, deployments: [] },
      ],
    })
    renderPanel()
    await screen.findByRole('link', { name: /Lab Studio/ })
    expect(screen.getAllByRole('link').map((l) => l.textContent)).toEqual([
      expect.stringContaining('My Studio'),
      expect.stringContaining('Lab Studio'),
    ])
  })

  it('shows the explanation as its empty state', async () => {
    listDeploymentsMock.mockResolvedValue([nextcloud])
    listDelegationsMock.mockResolvedValue({ delegates: [] })
    listSshKeysMock.mockResolvedValue([])
    renderPanel()
    expect(await screen.findByText(EXPLANATION)).toBeInTheDocument()
    expect(screen.queryAllByRole('link')).toHaveLength(0)
  })
})
