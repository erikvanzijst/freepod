import { Box } from '@mui/material'
import { Outlet } from 'react-router-dom'
import LanguageOutlinedIcon from '@mui/icons-material/LanguageOutlined'
import VpnKeyOutlinedIcon from '@mui/icons-material/VpnKeyOutlined'
import ReceiptLongOutlinedIcon from '@mui/icons-material/ReceiptLongOutlined'
import InsightsOutlinedIcon from '@mui/icons-material/InsightsOutlined'
import CommitRoundedIcon from '@mui/icons-material/CommitRounded'
import GavelRoundedIcon from '@mui/icons-material/GavelRounded'
import VerifiedUserOutlinedIcon from '@mui/icons-material/VerifiedUserOutlined'
import { PageHeading } from '../components/PageHeading'
import { SectionSidebar, type SectionNavItem } from '../components/SectionSidebar'

/**
 * The user's account. Composed of panels behind a section nav, the same shape
 * the admin area uses, so further account-level sections drop in beside SSH
 * keys without reworking the page. Its address stays `/settings`: released
 * `freepod` clients and App Studio images link there.
 */
const navItems: SectionNavItem[] = [
  { label: 'Handle', path: '/settings/handle', icon: <LanguageOutlinedIcon /> },
  { label: 'SSH keys', path: '/settings/ssh-keys', icon: <VpnKeyOutlinedIcon /> },
  { label: 'Git', path: '/settings/git', icon: <CommitRoundedIcon /> },
  { label: 'API access', path: '/settings/api-access', icon: <VerifiedUserOutlinedIcon /> },
  { label: 'Billing', path: '/settings/billing', icon: <ReceiptLongOutlinedIcon /> },
  { label: 'Usage', path: '/settings/usage', icon: <InsightsOutlinedIcon /> },
  { label: 'Terms', path: '/settings/terms', icon: <GavelRoundedIcon /> },
]

function Account() {
  return (
    <Box>
      <Box sx={{ mb: 3 }}>
        <PageHeading
          eyebrow="Your pod"
          title="Account"
          subtitle="How you identify yourself to the platform."
        />
      </Box>
      <Box sx={{ display: 'flex', gap: 3 }}>
        <SectionSidebar items={navItems} />
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Outlet />
        </Box>
      </Box>
    </Box>
  )
}

export default Account
