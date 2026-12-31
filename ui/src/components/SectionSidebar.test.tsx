import { fireEvent, render, screen } from '@testing-library/react'
import { ThemeProvider, createTheme } from '@mui/material'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { SectionSidebar } from './SectionSidebar'

function renderAt(width: number) {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: width <= Number(/max-width:([\d.]+)px/.exec(query)?.[1]),
    media: query,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }))
  render(
    <ThemeProvider theme={createTheme()}>
      <MemoryRouter>
        <SectionSidebar items={[{ label: 'Billing', path: '/settings/billing', icon: <svg /> }]} />
      </MemoryRouter>
    </ThemeProvider>,
  )
}

const toggle = (name: string) => screen.getByRole('button', { name: `${name} section navigation` })

afterEach(() => vi.unstubAllGlobals())

describe('SectionSidebar', () => {
  it('starts collapsed on a phone, and can be opened', () => {
    renderAt(390)
    fireEvent.click(toggle('Expand'))
    expect(toggle('Collapse')).toBeInTheDocument()
  })

  it('starts open on a wide screen, and can be collapsed', () => {
    renderAt(1440)
    fireEvent.click(toggle('Collapse'))
    expect(toggle('Expand')).toBeInTheDocument()
  })
})
