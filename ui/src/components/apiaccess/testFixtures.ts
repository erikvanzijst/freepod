import type { Deployment, SshKey } from '../../api/types'

export const STUDIO_ID = '11111111-1111-4111-8111-111111111111'
export const NEXTCLOUD_ID = '22222222-2222-4222-8222-222222222222'
export const BLOG_ID = '33333333-3333-4333-8333-333333333333'
export const WEDDING_ID = '44444444-4444-4444-8444-444444444444'

export function makeDeployment(overrides: Partial<Deployment> & { product?: string }): Deployment {
  const { product = 'Custom app', ...rest } = overrides
  return {
    id: BLOG_ID,
    desired_template_id: 1,
    hostname: 'blog-alex.freepod.app',
    user_id: 7,
    created_at: '2026-12-03T10:00:00Z',
    user: { id: 7, email: 'alex@example.com', is_admin: false, created_at: '2026-01-01T00:00:00Z' },
    desired_template: { id: 1, product: { id: 1, name: product, slug: product.toLowerCase().replace(/ /g, '') } } as Deployment['desired_template'],
    name: 'blog',
    namespace: 'ns',
    status: 'ready',
    generation: 2,
    power: { desired: 'running', applied: 'running' },
    api_scopes: [],
    ...rest,
  }
}

export const studio = makeDeployment({
  id: STUDIO_ID,
  name: 'My Studio',
  hostname: 'studio-alex.freepod.app',
  product: 'App Studio',
  api_scopes: ['deployments:write', 'git:write'],
  created_at: '2026-12-01T10:00:00Z',
  auth: { enabled: true, protocol: 'header', access: 'listed', listed_count: 2 },
})
export const nextcloud = makeDeployment({ id: NEXTCLOUD_ID, name: 'cloud', hostname: 'cloud-alex.freepod.app', product: 'Nextcloud' })
export const blog = makeDeployment({ id: BLOG_ID, name: 'blog' })
export const wedding = makeDeployment({ id: WEDDING_ID, name: 'wedding', hostname: 'wedding.example.com' })

export function makeKey(overrides: Partial<SshKey>): SshKey {
  return {
    fingerprint: 'SHA256:laptopXk2pL9vQe4sB7nH1cM0tR8wYf3aJ6uZdG5iKo',
    key_type: 'ssh-ed25519',
    bits: 256,
    label: 'laptop',
    public_key: 'ssh-ed25519 AAAA',
    scopes: '*',
    delegate: null,
    created_at: '2026-09-12T10:00:00Z',
    ...overrides,
  }
}

export const studioKey = makeKey({
  fingerprint: 'SHA256:studioq3Vt8yP0rN7kWc1aJ5mXo2eLs9dHf4uGzB6iT',
  label: 'opencode@studio',
  scopes: 'deployments:write git:write',
  delegate: `deployment:${STUDIO_ID}`,
  created_at: '2026-12-04T10:00:00Z',
})
