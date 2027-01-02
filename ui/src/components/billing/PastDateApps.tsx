import { useMemo, useState } from 'react'
import { Alert, Box, Button, Typography } from '@mui/material'
import { DataGrid, type GridColDef } from '@mui/x-data-grid'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { deleteDeployment } from '../../api/endpoints'
import type { PastDateApp } from '../../api/types'
import { formatBytes } from '../../utils/formatBytes'
import { ConfirmDeleteDialog } from '../ConfirmDeleteDialog'
import { fg } from '../landing/landingTokens'
import { BillingSection } from './BillingSection'
import { dayAndYear } from './billingDates'

/** The apps that nothing pays for and that were kept until a day that has passed. */
export function PastDateApps({ apps }: { apps: PastDateApp[] }) {
  const queryClient = useQueryClient()
  const [deleting, setDeleting] = useState<PastDateApp | null>(null)
  const remove = useMutation({
    mutationFn: (app: PastDateApp) => deleteDeployment(app.user_id, app.deployment_id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['admin-billing'] }),
  })
  const columns = useMemo<GridColDef<PastDateApp>[]>(
    () => [
      {
        field: 'name',
        headerName: 'App',
        flex: 1.2,
        minWidth: 200,
        renderCell: ({ row }) => (
          <Box sx={{ minWidth: 0, lineHeight: 1.35 }}>
            <Typography noWrap sx={{ fontSize: 14 }}>{row.name}</Typography>
            {row.hostname && <Typography noWrap sx={{ fontSize: 12.5, color: fg.faint }}>{row.hostname}</Typography>}
          </Box>
        ),
      },
      { field: 'email', headerName: 'Account', flex: 1, minWidth: 190 },
      { field: 'kept_until', headerName: 'Kept until', width: 160, valueFormatter: (date: string) => dayAndYear(date) },
      { field: 'stored_bytes', headerName: 'Stored', type: 'number', width: 110, valueFormatter: (bytes: number) => formatBytes(bytes) },
      {
        field: 'reminded_at',
        headerName: 'Last reminder',
        width: 170,
        valueFormatter: (date: string | null) => (date ? dayAndYear(date) : 'Not reminded'),
      },
      {
        field: 'delete',
        headerName: '',
        width: 100,
        align: 'right',
        sortable: false,
        disableColumnMenu: true,
        renderCell: ({ row }) => (
          <Button size="small" color="error" disabled={remove.isPending} onClick={() => setDeleting(row)}>Delete</Button>
        ),
      },
    ],
    [remove.isPending],
  )
  return (
    <BillingSection title="Kept past their date">
      {remove.isError && <Alert severity="error" sx={{ mb: 1.5 }}>{remove.error.message}</Alert>}
      <DataGrid
        rows={apps}
        columns={columns}
        getRowId={(row) => row.deployment_id}
        getRowHeight={() => 'auto'}
        autoHeight
        disableRowSelectionOnClick
        pageSizeOptions={[25, 50, 100]}
        hideFooter={apps.length <= 25}
        sx={{
          border: 0,
          '& .MuiDataGrid-columnHeaders': { bgcolor: 'action.hover' },
          '& .MuiDataGrid-cell': { display: 'flex', alignItems: 'center', py: 1 },
        }}
      />
      {deleting && (
        <ConfirmDeleteDialog
          name={deleting.name}
          subject="app"
          confirmValue={deleting.hostname ?? undefined}
          consequence={`It belongs to ${deleting.email}.`}
          onConfirm={() => {
            remove.mutate(deleting)
            setDeleting(null)
          }}
          onCancel={() => setDeleting(null)}
        />
      )}
    </BillingSection>
  )
}
