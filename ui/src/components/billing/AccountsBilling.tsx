import { useMemo, useState } from 'react'
import { Button, InputAdornment, TextField } from '@mui/material'
import { Search } from '@mui/icons-material'
import { DataGrid, type GridColDef } from '@mui/x-data-grid'
import type { AccountBilling, BillingOverview } from '../../api/types'
import { formatCents } from '../../utils/money'
import { BillingSection } from './BillingSection'
import { monthName } from './billingDates'

interface AccountsBillingProps {
  overview: BillingOverview | undefined
  loading: boolean
  onGrant: (account: AccountBilling) => void
}

const apps = ({ running, stopped }: AccountBilling) =>
  [running && `${running} running`, stopped && `${stopped} stopped`].filter(Boolean).join(', ') || '–'

const amount = { type: 'number', valueFormatter: (cents: number) => formatCents(cents) } as const

export function AccountsBilling({ overview, loading, onGrant }: AccountsBillingProps) {
  const [search, setSearch] = useState('')
  const columns = useMemo<GridColDef<AccountBilling>[]>(
    () => [
      { field: 'email', headerName: 'Account', flex: 1.4, minWidth: 200 },
      {
        field: 'apps',
        headerName: 'Apps',
        flex: 1,
        minWidth: 170,
        valueGetter: (_value, row) => row.running + row.stopped,
        renderCell: ({ row }) => apps(row),
      },
      { field: 'used_cents', headerName: overview ? `Used in ${monthName(overview.month_start)}` : 'Used', width: 170, ...amount },
      { field: 'credit_left_cents', headerName: 'Credit', width: 120, ...amount },
      {
        field: 'grant',
        headerName: '',
        width: 140,
        align: 'right',
        sortable: false,
        disableColumnMenu: true,
        renderCell: ({ row }) => <Button size="small" onClick={() => onGrant(row)}>Grant credit</Button>,
      },
    ],
    [overview, onGrant],
  )
  const wanted = search.trim().toLowerCase()
  const rows = (overview?.accounts ?? []).filter((a) => a.email.toLowerCase().includes(wanted))

  return (
    <BillingSection title="Accounts">
      <TextField
        size="small"
        placeholder="Search by email"
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        sx={{ mb: 1, width: 320, maxWidth: 1 }}
        slotProps={{ input: { startAdornment: <InputAdornment position="start"><Search fontSize="small" /></InputAdornment> } }}
      />
      <DataGrid
        rows={rows}
        columns={columns}
        getRowId={(row) => row.user_id}
        loading={loading}
        autoHeight
        disableRowSelectionOnClick
        initialState={{ sorting: { sortModel: [{ field: 'used_cents', sort: 'desc' }] } }}
        pageSizeOptions={[25, 50, 100]}
        sx={{ border: 0, '& .MuiDataGrid-columnHeaders': { bgcolor: 'action.hover' } }}
      />
    </BillingSection>
  )
}
