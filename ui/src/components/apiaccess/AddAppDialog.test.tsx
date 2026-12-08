import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../../api/client'
import type { Deployment } from '../../api/types'
import { AddAppDialog } from './AddAppDialog'
import { BLOG_ID, STUDIO_ID, WEDDING_ID, blog, makeDeployment, nextcloud, studio, wedding } from './testFixtures'
import type { DelegateInfo } from './useApiAccess'

const addToSelectionMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  addToSelection: (...args: unknown[]) => addToSelectionMock(...args),
}))

const leaving = makeDeployment({ id: 'leaving', name: 'leaving', status: 'deleting' })
const onClose = vi.fn()

function renderDialog(delegateDeployment: Deployment = studio, initialName?: string) {
  const delegate: DelegateInfo = { deployment: delegateDeployment, selection: [BLOG_ID], keys: [] }
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <AddAppDialog
        userId={7}
        delegate={delegate}
        deployments={[delegateDeployment, nextcloud, blog, wedding, leaving]}
        initialName={initialName}
        onClose={onClose}
      />
    </QueryClientProvider>,
  )
}

const options = () => screen.getAllByRole('option').map((o) => within(o).getByTestId('app-name').textContent)

beforeEach(() => {
  addToSelectionMock.mockReset().mockResolvedValue(null)
  onClose.mockReset()
})

describe('AddAppDialog', () => {
  it('offers neither the studio, its selection, nor apps being deleted', () => {
    renderDialog()
    expect(screen.getByRole('dialog', { name: 'Grant My Studio access to an app' })).toBeInTheDocument()
    expect(options()).toEqual(['cloud', 'wedding'])
    expect(screen.getByRole('button', { name: 'Continue' })).toBeDisabled()
  })

  it('searches by name or address, and says when nothing matches', () => {
    renderDialog()
    const search = screen.getByPlaceholderText(/Search your apps/)
    fireEvent.change(search, { target: { value: 'example.com' } })
    expect(options()).toEqual(['wedding'])
    fireEvent.change(search, { target: { value: 'zzz' } })
    expect(screen.queryByRole('option')).not.toBeInTheDocument()
    expect(
      screen.getByText("None of your other apps match. Apps My Studio can already see or control aren't listed."),
    ).toBeInTheDocument()
  })

  it('states what a shared studio with write access will be able to do', () => {
    renderDialog()
    fireEvent.click(screen.getByRole('option', { name: /wedding/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
    expect(screen.getByText('Let My Studio manage wedding?')).toBeInTheDocument()
    expect(screen.getByText('My Studio will be able to:')).toBeInTheDocument()
    expect(screen.getByText("change wedding's code and settings, stop it, and delete it;")).toBeInTheDocument()
    expect(screen.getByText('read its settings, secrets, database password and logs;')).toBeInTheDocument()
    expect(screen.getByText('open a shell and its files with SSH keys My Studio adds.')).toBeInTheDocument()
    expect(screen.getByText('So will the 2 people you shared My Studio with.')).toBeInTheDocument()
    expect(addToSelectionMock).not.toHaveBeenCalled()
  })

  it('states what read-only access means, with no shared line when not shared', () => {
    const reader = makeDeployment({ id: STUDIO_ID, name: 'Reader', api_scopes: ['deployments:read'] })
    renderDialog(reader)
    fireEvent.click(screen.getByRole('option', { name: /wedding/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
    expect(screen.getByText('Let Reader see wedding?')).toBeInTheDocument()
    expect(screen.getByText("see wedding's settings, releases, builds and build logs, and its source.")).toBeInTheDocument()
    expect(screen.queryByText(/you shared/)).not.toBeInTheDocument()
  })

  it('confirms with PUT and closes', async () => {
    renderDialog()
    fireEvent.click(screen.getByRole('option', { name: /wedding/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
    fireEvent.click(screen.getByRole('button', { name: 'Let My Studio manage wedding' }))
    await waitFor(() => expect(addToSelectionMock).toHaveBeenCalledWith(7, STUDIO_ID, WEDDING_ID))
    await waitFor(() => expect(onClose).toHaveBeenCalled())
  })

  it('stays open with an inline error when the app can no longer be added', async () => {
    addToSelectionMock.mockRejectedValue(new ApiError('Deployment not found', 404))
    renderDialog()
    fireEvent.click(screen.getByRole('option', { name: /wedding/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
    fireEvent.click(screen.getByRole('button', { name: 'Let My Studio manage wedding' }))
    expect(await screen.findByText(/wedding can no longer be added/)).toBeInTheDocument()
    expect(onClose).not.toHaveBeenCalled()
  })

  it('goes back to the picker with the choice kept', () => {
    renderDialog()
    fireEvent.click(screen.getByRole('option', { name: /wedding/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
    fireEvent.click(screen.getByRole('button', { name: 'Back' }))
    expect(screen.getByRole('option', { name: /wedding/ })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('button', { name: 'Continue' })).toBeEnabled()
  })
})
