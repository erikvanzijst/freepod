import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import type { UsageQuery, UsageReport } from '../../api/types'
import { UsageExplorer } from './UsageExplorer'
import { byResource } from './usageBreakdowns'

vi.mock('./UsageChart', () => ({
  USAGE_CHART_HEIGHT: 320,
  UsageChart: () => <div data-testid="chart" />,
}))

function report(query: UsageQuery, cost: string | null): UsageReport {
  return {
    user_id: 1,
    start: query.start.toISOString(),
    end: query.end.toISOString(),
    bucket: query.bucket,
    currency: 'EUR',
    recorded_through: null,
    columns: ['window_start', 'metric', 'unit', 'value', 'cost'],
    rows:
      cost == null
        ? []
        : [[query.start.toISOString().slice(0, 19), 'cpu_core_hours', 'core_hours', '1', cost]],
  } as UsageReport
}

type Pending = { query: UsageQuery; resolve: (r: UsageReport) => void; reject: (e: Error) => void }
let pending: Pending[]

function renderExplorer() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/usage?period=month&at=2026-12-01']}>
        <UsageExplorer
          title="Usage"
          description=""
          scope={['user', 1]}
          enabled
          fetchReport={(query) =>
            new Promise((resolve, reject) => pending.push({ query, resolve, reject }))
          }
          fetchCsv={vi.fn()}
          csvGroupBy={['metric']}
          csvName="usage"
          breakdowns={[byResource]}
        />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const answerNext = async (cost: string | null) => {
  await waitFor(() => expect(pending).toHaveLength(1))
  const { query, resolve } = pending.pop()!
  resolve(report(query, cost))
}

beforeEach(() => {
  pending = []
})
afterEach(() => vi.clearAllMocks())

test('a view that is still loading says so, and claims neither a total nor no usage', async () => {
  renderExplorer()
  expect(screen.getByRole('status')).toHaveTextContent('Loading usage')
  await answerNext('3')
  expect(await screen.findByTestId('chart')).toBeInTheDocument()
  expect(screen.queryByRole('status')).not.toBeInTheDocument()

  fireEvent.click(screen.getByRole('button', { name: /year/i }))

  expect(screen.getByRole('status')).toHaveTextContent('Loading usage')
  expect(screen.queryByText(/No usage recorded/)).not.toBeInTheDocument()
  expect(screen.queryByTestId('chart')).not.toBeInTheDocument()
  expect(screen.queryByText(/€/)).not.toBeInTheDocument()

  await answerNext('5')
  expect(await screen.findByTestId('chart')).toBeInTheDocument()
  expect(screen.queryByRole('status')).not.toBeInTheDocument()
})

test('no usage is reported once the view has loaded empty', async () => {
  renderExplorer()
  await answerNext(null)

  expect(await screen.findByText('No usage recorded for this month.')).toBeInTheDocument()
  expect(screen.queryByRole('status')).not.toBeInTheDocument()
})

test('a view that fails to load shows the error instead of the indicator', async () => {
  renderExplorer()
  await waitFor(() => expect(pending).toHaveLength(1))
  pending.pop()!.reject(new Error('boom'))

  expect(await screen.findByRole('alert')).toHaveTextContent('boom')
  expect(screen.queryByRole('status')).not.toBeInTheDocument()
  expect(screen.queryByText(/No usage recorded/)).not.toBeInTheDocument()
})
