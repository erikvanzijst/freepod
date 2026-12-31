import { lazy, Suspense, useEffect } from 'react'
import { Navigate, Outlet, Route, Routes, useLocation } from 'react-router-dom'
import AppShell from './components/AppShell'
import Dashboard from './pages/Dashboard'
import Landing from './pages/Landing'
import Account from './pages/Account'
import LegalDoc from './pages/LegalDoc'
import DevLanding from './pages/DevLanding'
import AppPage from './pages/AppPage'
import AppsGallery from './pages/AppsGallery'
import Unsubscribe from './pages/Unsubscribe'
import ScrollToTop from './components/ScrollToTop'
import { FeedbackProvider } from './components/feedback/FeedbackProvider'
import { AuthProvider, useAuth } from './state/AuthContext'
import { behindPlatformEdge, signInUrl } from './state/platformSession'

// The admin area is the only consumer of Monaco (via the template tabs) and is
// visited rarely, so the whole admin surface is code-split out of the initial
// bundle. Panels use named exports, hence the `default` adapter React.lazy
// requires.
const Admin = lazy(() => import('./pages/Admin'))
const ProductsPanel = lazy(() =>
  import('./components/ProductsPanel').then((m) => ({ default: m.ProductsPanel })),
)
const DeploymentsPanel = lazy(() =>
  import('./components/DeploymentsPanel').then((m) => ({ default: m.DeploymentsPanel })),
)
const UsersPanel = lazy(() =>
  import('./components/UsersPanel').then((m) => ({ default: m.UsersPanel })),
)
const HandlePanel = lazy(() =>
  import('./components/handle/HandlePanel').then((m) => ({ default: m.HandlePanel })),
)
const AdminUsagePanel = lazy(() =>
  import('./components/AdminUsagePanel').then((m) => ({ default: m.AdminUsagePanel })),
)
const FeedbackPanel = lazy(() =>
  import('./components/feedback/admin/FeedbackPanel').then((m) => ({ default: m.FeedbackPanel })),
)
const FeedbackDetail = lazy(() =>
  import('./components/feedback/admin/FeedbackDetail').then((m) => ({ default: m.FeedbackDetail })),
)
const BillingPanel = lazy(() =>
  import('./components/billing/BillingPanel').then((m) => ({ default: m.BillingPanel })),
)
const AdminBillingPanel = lazy(() =>
  import('./components/billing/AdminBillingPanel').then((m) => ({ default: m.AdminBillingPanel })),
)
const UsagePanel = lazy(() =>
  import('./components/UsagePanel').then((m) => ({ default: m.UsagePanel })),
)
const SshKeysPanel = lazy(() =>
  import('./components/SshKeysPanel').then((m) => ({ default: m.SshKeysPanel })),
)
const TermsPanel = lazy(() =>
  import('./components/TermsPanel').then((m) => ({ default: m.TermsPanel })),
)
const GitPanel = lazy(() =>
  import('./components/git/GitPanel').then((m) => ({ default: m.GitPanel })),
)
const ApiAccessPanel = lazy(() =>
  import('./components/apiaccess/ApiAccessPanel').then((m) => ({ default: m.ApiAccessPanel })),
)
const DelegatePage = lazy(() =>
  import('./components/apiaccess/DelegatePage').then((m) => ({ default: m.DelegatePage })),
)

/**
 * Layout route that wraps the signed-in app pages in the AppShell chrome. The
 * Suspense boundary here covers the lazily-loaded admin routes (Admin and its
 * panels) that render into this Outlet.
 */
function AppShellLayout() {
  return (
    <AppShell>
      <Suspense fallback={null}>
        <Outlet />
      </Suspense>
    </AppShell>
  )
}

/**
 * A signed-out visit to a page linked from outside the app, such as the CLI's
 * link to the terms: sign in and come back to it, rather than the landing page.
 */
function SignInFirst() {
  const { pathname, search } = useLocation()
  useEffect(() => {
    if (behindPlatformEdge) window.location.assign(signInUrl(pathname + search))
  }, [pathname, search])
  return behindPlatformEdge ? null : <Landing />
}

/**
 * Auth-aware root: the same '/' URL serves the anonymous landing page to
 * visitors and the provisioning dashboard to signed-in users. Legal documents
 * live at /legal/:slug and render bare (outside the AppShell/landing chrome) so
 * they print cleanly and stay reachable whether or not the visitor is signed in.
 * The developer landing page at /dev is public in the same way, and so is
 * /unsubscribe/:id, which emails link to.
 */
function AuthedApp() {
  const { user, loading } = useAuth()

  // Avoid flashing the landing page while the initial /api/me check runs.
  if (loading) return null

  return (
    <Routes>
      <Route path="/legal/:slug" element={<LegalDoc />} />
      <Route path="/dev" element={<DevLanding />} />
      <Route path="/apps" element={<AppsGallery />} />
      <Route path="/apps/:slug" element={<AppPage />} />
      <Route path="/unsubscribe/:id" element={<Unsubscribe />} />
      {user ? (
        <Route element={<AppShellLayout />}>
          <Route path="/" element={<Dashboard />} />
          <Route path="/settings" element={<Account />}>
            <Route index element={<Navigate to="handle" replace />} />
            <Route path="handle" element={<HandlePanel />} />
            <Route path="ssh-keys" element={<SshKeysPanel />} />
            <Route path="git" element={<GitPanel />} />
            <Route path="api-access" element={<ApiAccessPanel />} />
            <Route path="api-access/:deploymentId" element={<DelegatePage />} />
            <Route path="billing" element={<BillingPanel />} />
            <Route path="usage" element={<UsagePanel />} />
            <Route path="terms" element={<TermsPanel />} />
          </Route>
          <Route path="/admin" element={<Admin />}>
            <Route index element={<Navigate to="products" replace />} />
            <Route path="products" element={<ProductsPanel />} />
            <Route path="deployments" element={<DeploymentsPanel />} />
            <Route path="users" element={<UsersPanel />} />
            <Route path="billing" element={<AdminBillingPanel />} />
            <Route path="usage" element={<AdminUsagePanel />} />
            <Route path="feedback" element={<FeedbackPanel />} />
            <Route path="feedback/:id" element={<FeedbackDetail />} />
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      ) : (
        <>
          <Route path="/settings/terms" element={<SignInFirst />} />
          <Route path="*" element={<Landing />} />
        </>
      )}
    </Routes>
  )
}

function App() {
  return (
    <AuthProvider>
      <ScrollToTop />
      <FeedbackProvider>
        <AuthedApp />
      </FeedbackProvider>
    </AuthProvider>
  )
}

export default App
