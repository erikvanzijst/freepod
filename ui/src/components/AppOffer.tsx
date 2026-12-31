import { Box, Stack, Typography } from '@mui/material'
import CheckRounded from '@mui/icons-material/CheckRounded'
import { useQuery } from '@tanstack/react-query'
import { getProductListing } from '../api/endpoints'

/** What an app offers, from its store listing; nothing for an app that lists no features. */
export function AppOffer({ productId }: { productId: number }) {
  const listing = useQuery({
    queryKey: ['product-listing', productId],
    queryFn: () => getProductListing(productId),
  })
  const features = listing.data?.features ?? []
  if (features.length === 0) return null

  return (
    <Box
      component="ul"
      aria-label="Features"
      sx={{
        m: 0,
        mb: 3,
        px: 2.5,
        py: 2,
        listStyle: 'none',
        display: 'grid',
        gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' },
        columnGap: 3,
        rowGap: 0.75,
        border: 1,
        borderColor: 'divider',
        borderRadius: '12px',
        bgcolor: 'action.hover',
      }}
    >
      {features.map((feature) => (
        <Stack key={feature.title} component="li" direction="row" spacing={1} alignItems="center">
          <CheckRounded sx={{ fontSize: 18, color: 'primary.main' }} />
          <Typography variant="body2">{feature.title}</Typography>
        </Stack>
      ))}
    </Box>
  )
}
