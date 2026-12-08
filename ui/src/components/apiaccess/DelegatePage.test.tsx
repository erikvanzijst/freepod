import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { DelegatePage } from './DelegatePage'
import {
  BLOG_ID,
  NEXTCLOUD_ID,
  STUDIO_ID,
  WEDDING_ID,
  blog,
  makeKey,
  nextcloud,
  studio,
  studioKey,
  wedding,
} from './testFixtures'

const listDeploymentsMock = vi.fn()
const listDelegationsMock = vi.fn()
const listSshKeysMock = vi.fn()
const addToSelectionMock = vi.fn()
const removeFromSelectionMock = vi.fn()
const deleteSshKeyMock = vi.fn()
const getDeploymentAccessMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  listDeployments: (...args: unknown[]) => listDeploymentsMock(...args),
  listDelegations: (...args: unknown[]) => listDelegationsMock(...args),
  listSshKeys: (...args: unknown[]) => listSshKeysMock(...args),
  addToSelection: (...args: unknown[]) => addToSelectionMock(...args),
  removeFromSelection: (...args: unknown[]) => removeFromSelectionMock(...args),
  deleteSshKey: (...args: unknown[]) => deleteSshKeyMock(...args),
  getDeploymentAccess: (...args: unknown[]) => getDeploymentAccessMock(...args),
  addDeploymentAccess: vi.fn(),
  removeDeploymentAccess: vi.fn(),
}))

vi.mock('../../state/AuthContext', () => ({
  useAuth: () => ({ user: { id: 7, email: 'alex@example.com', is_admin: false, created_at: '2026-01-01T00:00:00Z' } }),
}))

function LocationProbe() {
  return <span data-testid="location-search">{useLocation().search}</span>
}

function renderPage(id = STUDIO_ID, query = '') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <MemoryRouter initialEntries={[`/settings/api-access/${id}${query}`]}>
      <QueryClientProvider client={client}>
        <Routes>
          <Route path="/settings/api-access/:deploymentId" element={<><DelegatePage /><LocationProbe /></>} />
        </Routes>
      </QueryClientProvider>
    </MemoryRouter>,
  )
}

const laptop = makeKey({})

beforeEach(() => {
  listDeploymentsMock.mockReset().mockResolvedValue([studio, nextcloud, blog, wedding])
  listDelegationsMock.mockReset().mockResolvedValue({ delegates: [{ deployment_id: STUDIO_ID, deployments: [BLOG_ID] }] })
  listSshKeysMock.mockReset().mockResolvedValue([laptop, studioKey])
  addToSelectionMock.mockReset().mockResolvedValue(null)
  removeFromSelectionMock.mockReset().mockResolvedValue(null)
  deleteSshKeyMock.mockReset().mockResolvedValue(null)
  getDeploymentAccessMock.mockReset().mockResolvedValue({
    enabled: true, protocol: 'header', access: 'listed', owner_email: 'alex@example.com', limit: 500, entries: [],
  })
})

describe('DelegatePage', () => {
  it("shows a shared studio's page, section by section", async () => {
    renderPage()
    expect(await screen.findByRole('heading', { name: 'My Studio' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'API access' })).toHaveAttribute('href', '/settings/api-access')
    expect(screen.getByText('App Studio · studio-alex.freepod.app · added Dec 1, 2026')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Open app/ })).toHaveAttribute('href', 'https://studio-alex.freepod.app')

    expect(screen.getByText(/My Studio is shared with 2 others, and everyone who can open it acts with this access/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: "Change who it's shared with" }))
    expect(await screen.findByRole('heading', { name: 'Share' })).toBeInTheDocument()
    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' })

    expect(screen.getByText('Set by the App Studio product.')).toBeInTheDocument()
    expect(screen.getAllByText('Read and write')).toHaveLength(2)
    expect(screen.getByText('No access')).toBeInTheDocument()
    expect(screen.getByTestId('verbatim-scopes')).toHaveTextContent('deployments:write git:write')

    const apps = screen.getAllByTestId('selected-app')
    expect(apps).toHaveLength(1)
    expect(apps[0]).toHaveTextContent('blog')
    expect(apps[0]).toHaveTextContent('Custom app · blog-alex.freepod.app')
    expect(screen.getByText("Apps it builds are added on their own. Your other apps don't exist for it.")).toBeInTheDocument()

    expect(screen.getByText('opencode@studio')).toBeInTheDocument()
    expect(screen.queryByText('laptop')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Remove opencode@studio' }))
    expect(await screen.findByText(/Any machine holding this key will lose access/)).toBeInTheDocument()

    expect(screen.getByText(/To disconnect My Studio altogether, delete it from your/)).toBeInTheDocument()
  })

  it('shows no warning when it is not shared, and a line when it added no keys', async () => {
    listDeploymentsMock.mockResolvedValue([{ ...studio, auth: { ...studio.auth!, listed_count: 0 } }, blog])
    listSshKeysMock.mockResolvedValue([laptop])
    renderPage()
    expect(await screen.findByRole('heading', { name: 'My Studio' })).toBeInTheDocument()
    expect(screen.queryByText(/is shared with/)).not.toBeInTheDocument()
    expect(screen.getByText("My Studio hasn't added any SSH keys.")).toBeInTheDocument()
  })

  it.each([
    ['a Nextcloud', NEXTCLOUD_ID],
    ['an unknown id', '99999999-9999-4999-8999-999999999999'],
  ])('shows nothing for %s', async (_, id) => {
    renderPage(id)
    expect(await screen.findByText('Nothing to show here')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Back to API access' })).toHaveAttribute('href', '/settings/api-access')
  })

  it('shows nothing for a delegate whose deletion failed', async () => {
    listDeploymentsMock.mockResolvedValue([{ ...studio, status: 'error' }, blog])
    listDelegationsMock.mockResolvedValue({ delegates: [] })
    renderPage()
    expect(await screen.findByText('Nothing to show here')).toBeInTheDocument()
  })

  it('removes at once, keeps the row dimmed with Undo, and Undo adds it back', async () => {
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Remove blog from My Studio' }))
    await waitFor(() => expect(removeFromSelectionMock).toHaveBeenCalledWith(7, STUDIO_ID, BLOG_ID))
    listDelegationsMock.mockResolvedValue({ delegates: [{ deployment_id: STUDIO_ID, deployments: [] }] })
    const undo = await screen.findByRole('button', { name: 'Undo' })
    expect(screen.getByTestId('selected-app')).toHaveStyle({ opacity: '0.45' })
    expect(screen.getByText("Removing an app only takes My Studio's access away. The app keeps running.")).toBeInTheDocument()

    listDelegationsMock.mockResolvedValue({ delegates: [{ deployment_id: STUDIO_ID, deployments: [BLOG_ID] }] })
    fireEvent.click(undo)
    await waitFor(() => expect(addToSelectionMock).toHaveBeenCalledWith(7, STUDIO_ID, BLOG_ID))
    expect(await screen.findByRole('button', { name: 'Remove blog from My Studio' })).toBeInTheDocument()
  })

  describe('?add=<name, hostname or id>', () => {
    it('opens the dialog with a known app selected and clears the parameter', async () => {
      renderPage(STUDIO_ID, '?add=WEDDING')
      const dialog = await screen.findByRole('dialog', { name: 'Grant My Studio access to an app' })
      expect(within(dialog).getByRole('option', { name: /wedding/ })).toHaveAttribute('aria-selected', 'true')
      expect(within(dialog).getByRole('button', { name: 'Continue' })).toBeEnabled()
      await waitFor(() => expect(screen.getByTestId('location-search')).toBeEmptyDOMElement())
      expect(addToSelectionMock).not.toHaveBeenCalled()
    })

    it.each([
      ['id', WEDDING_ID],
      ['hostname', 'Wedding.Example.com'],
    ])('selects an app named by its %s', async (_kind, value) => {
      renderPage(STUDIO_ID, `?add=${value}`)
      const dialog = await screen.findByRole('dialog', { name: 'Grant My Studio access to an app' })
      expect(within(dialog).getByRole('option', { name: /wedding/ })).toHaveAttribute('aria-selected', 'true')
    })

    it('keeps the parameter until the page can open the dialog', async () => {
      listDeploymentsMock.mockReturnValue(new Promise(() => {}))
      renderPage(STUDIO_ID, '?add=wedding')
      await screen.findByRole('progressbar')
      expect(screen.getByTestId('location-search')).toHaveTextContent('?add=wedding')
    })

    it('searches an unknown name with nothing selected', async () => {
      renderPage(STUDIO_ID, '?add=nothing-like-it')
      const dialog = await screen.findByRole('dialog')
      expect(within(dialog).getByPlaceholderText(/Search your apps/)).toHaveValue('nothing-like-it')
      expect(within(dialog).queryByRole('option')).not.toBeInTheDocument()
      expect(within(dialog).getByRole('button', { name: 'Continue' })).toBeDisabled()
    })

    it('searches, without selecting, an app already in the selection', async () => {
      renderPage(STUDIO_ID, '?add=blog')
      const dialog = await screen.findByRole('dialog')
      expect(within(dialog).getByPlaceholderText(/Search your apps/)).toHaveValue('blog')
      expect(within(dialog).getByText(/None of your other apps match/)).toBeInTheDocument()
      expect(addToSelectionMock).not.toHaveBeenCalled()
    })
  })

  it('lists an app added through the dialog', async () => {
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Add an app' }))
    fireEvent.click(screen.getByRole('option', { name: /wedding/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
    listDelegationsMock.mockResolvedValue({ delegates: [{ deployment_id: STUDIO_ID, deployments: [BLOG_ID, WEDDING_ID] }] })
    fireEvent.click(screen.getByRole('button', { name: 'Let My Studio manage wedding' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    await waitFor(() => expect(screen.getAllByTestId('selected-app')).toHaveLength(2))
  })
})
