import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../api/client'
import { Unsubscribe } from './Unsubscribe'

const getMock = vi.fn()
const setMock = vi.fn()

vi.mock('../api/endpoints', () => ({
  getUnsubscribe: (...args: unknown[]) => getMock(...args),
  setUnsubscribed: (...args: unknown[]) => setMock(...args),
}))

const description = 'when someone creates an account'

function renderPage() {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={['/unsubscribe/42']}>
        <Routes>
          <Route path="/unsubscribe/:id" element={<Unsubscribe />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('Unsubscribe', () => {
  beforeEach(() => {
    getMock.mockReset()
    setMock.mockReset()
  })

  it('unsubscribes only on the button, and can undo it', async () => {
    getMock.mockResolvedValue({ description, unsubscribed: false })
    setMock.mockImplementation(async (_id: string, unsubscribed: boolean) => ({ description, unsubscribed }))
    renderPage()

    expect(await screen.findByText(/We email you when someone creates an account\./)).toBeInTheDocument()
    expect(setMock).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'Unsubscribe' }))
    expect(await screen.findByText("You're unsubscribed")).toBeInTheDocument()
    expect(setMock).toHaveBeenLastCalledWith('42', true)

    fireEvent.click(screen.getByRole('button', { name: 'Turn these emails back on' }))
    expect(await screen.findByText('These emails are back on')).toBeInTheDocument()
    expect(setMock).toHaveBeenLastCalledWith('42', false)
  })

  it('says so when the change fails', async () => {
    getMock.mockResolvedValue({ description, unsubscribed: false })
    setMock.mockRejectedValue(new Error('offline'))
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Unsubscribe' }))
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent("That didn't work"))
    expect(screen.getByRole('button', { name: 'Unsubscribe' })).toBeEnabled()
  })

  it.each([404, 422])('explains a link that does not work (%i)', async (status) => {
    getMock.mockRejectedValue(new ApiError('nope', status))
    renderPage()
    expect(await screen.findByText("This link doesn't work")).toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })
})
