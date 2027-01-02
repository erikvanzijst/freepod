import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Deployment } from '../../api/types'
import { deploymentView, powerLabel } from './deploymentView'

function deployment(overrides: Partial<Deployment> = {}): Deployment {
  return {
    id: 'd1',
    desired_template_id: 1,
    hostname: 'photos.example.test',
    user_id: 1,
    created_at: '2026-08-01T00:00:00Z',
    user: { id: 1, email: 'o@example.com', is_admin: false, created_at: '2026-08-01T00:00:00Z' },
    desired_template: { id: 1, version: '1.120.2', product: { id: 2, name: 'Immich' } } as Deployment['desired_template'],
    applied_template: { id: 1, version: '1.120.2', product: { id: 2, name: 'Immich' } } as Deployment['desired_template'],
    name: 'immich-x1',
    namespace: 'ns',
    status: 'ready',
    power: { desired: 'running', applied: 'running' },
    api_scopes: [],
    generation: 1,
    ...overrides,
  }
}

describe('deploymentView status', () => {
  it.each([
    [{ status: 'ready' }, 'Running', 'ok'],
    [{ status: 'provisioning', generation: 1 }, 'Setting up', 'busy'],
    [{ status: 'error' }, 'Needs attention', 'problem'],
    [{ status: 'deleting' }, 'Removing', 'muted'],
  ] as const)('%o reads as %s', (overrides, label, tone) => {
    const view = deploymentView(deployment(overrides as Partial<Deployment>))
    expect(view.status.label).toBe(label)
    expect(view.status.tone).toBe(tone)
  })

  it('names the version an update moves to', () => {
    const view = deploymentView(
      deployment({
        status: 'provisioning',
        generation: 3,
        desired_template: { ...deployment().desired_template, version: '1.121.0' },
      }),
    )
    expect(view.status.label).toBe('Updating to 1.121.0')
  })

  it('says "Applying changes" when the version stays the same', () => {
    expect(deploymentView(deployment({ status: 'provisioning', generation: 3 })).status.label).toBe('Applying changes')
  })

  it('cannot be opened before its first setup finishes', () => {
    expect(deploymentView(deployment({ status: 'provisioning', generation: 1 })).openable).toBe(false)
    expect(deploymentView(deployment({ status: 'provisioning', generation: 3 })).openable).toBe(true)
  })
})

describe('deploymentView problems', () => {
  it('explains an error and keeps the raw message as details', () => {
    const problem = deploymentView(deployment({ status: 'error', last_error: 'helm: timed out' })).problem
    expect(problem?.title).toBe('Something went wrong')
    expect(problem?.message).toContain('contact support')
    expect(problem?.details).toBe('helm: timed out')
  })

  it('links to support with the deployment and its error filled in', () => {
    const link = deploymentView(deployment({ status: 'error', last_error: 'helm: timed out' })).problem?.support ?? ''
    expect(link).toMatch(/^mailto:support@freepod\.eu\?/)
    const params = new URLSearchParams(link.split('?')[1])
    expect(params.get('subject')).toBe('Help with photos.example.test')
    expect(params.get('body')).toContain('Deployment: d1')
    expect(params.get('body')).toContain('Error: helm: timed out')
  })

  it('has none when all is well', () => {
    expect(deploymentView(deployment()).problem).toBeUndefined()
  })
})

describe('deploymentView version', () => {
  it('labels the running version', () => {
    expect(deploymentView(deployment()).versionLabel).toBe('v1.120.2')
  })
})

describe('deploymentView docs', () => {
  const withSlug = (slug: string | null) =>
    deployment({ desired_template: { id: 1, product: { id: 2, name: 'Immich', slug } } as Deployment['desired_template'] })

  it('links a catalog app to its product guide', () => {
    expect(deploymentView(withSlug('immich')).docsUrl).toBe('/docs/apps/products/immich')
  })

  it('links a custom deployment to the developer docs', () => {
    expect(deploymentView(withSlug('custom')).docsUrl).toBe('/docs/developers')
  })

  it('has no docs for a product outside the catalog', () => {
    expect(deploymentView(withSlug(null)).docsUrl).toBeNull()
  })
})

describe('deploymentView power', () => {
  const power = (desired: 'running' | 'stopped', applied: 'running' | 'stopped', reason: 'manual' | 'payment' | 'maintenance' | null = null) =>
    ({ power: { desired, applied, reason } }) as Partial<Deployment>

  it.each([
    [power('stopped', 'stopped', 'manual'), 'Stopped', 'muted', false],
    [power('stopped', 'running', 'manual'), 'Stopping', 'busy', true],
    [power('running', 'stopped'), 'Starting', 'busy', true],
    [power('running', 'running'), 'Running', 'ok', false],
  ] as const)('%o reads as %s', (overrides, label, tone, progress) => {
    const view = deploymentView(deployment(overrides))
    expect(view.status).toMatchObject({ label, tone, progress })
  })

  it('keeps the existing labels while not ready', () => {
    expect(deploymentView(deployment({ status: 'error', ...power('stopped', 'stopped', 'manual') })).status.label).toBe(
      'Needs attention',
    )
    expect(deploymentView(deployment({ status: 'provisioning', generation: 3, ...power('stopped', 'stopped', 'manual') })).status.label).toBe(
      'Applying changes',
    )
  })

  it('offers Stop on a ready app meant to be running', () => {
    expect(deploymentView(deployment(power('running', 'running')))).toMatchObject({ canStop: true, canStart: false })
    expect(deploymentView(deployment(power('running', 'stopped')))).toMatchObject({ canStop: true, canStart: false })
  })

  it('offers Start in place of Stop on an app its owner stopped', () => {
    expect(deploymentView(deployment(power('stopped', 'stopped', 'manual')))).toMatchObject({ canStop: false, canStart: true })
    expect(deploymentView(deployment(power('stopped', 'running', 'manual')))).toMatchObject({ canStop: false, canStart: true })
  })

  it('offers neither for a stop the owner cannot lift', () => {
    expect(deploymentView(deployment(power('stopped', 'stopped', 'payment')))).toMatchObject({ canStop: false, canStart: false })
  })

  it.each([power('stopped', 'running', 'maintenance'), power('stopped', 'stopped', 'maintenance')])(
    'shows maintenance and offers no action for %o',
    (overrides) => {
      const view = deploymentView(deployment(overrides))
      expect(view.status).toMatchObject({ label: 'Maintenance', tone: 'waiting', progress: true })
      expect(view).toMatchObject({ canStop: false, canStart: false, canEdit: false, canRemove: true })
    },
  )

  it('offers no edit for a failed app under maintenance', () => {
    expect(deploymentView(deployment({ status: 'error', ...power('stopped', 'stopped', 'maintenance') })).canEdit).toBe(false)
  })

  it.each(['error', 'provisioning', 'deleting'] as const)('offers neither while %s', (status) => {
    expect(deploymentView(deployment({ status, ...power('stopped', 'stopped', 'manual') }))).toMatchObject({
      canStop: false,
      canStart: false,
    })
    expect(deploymentView(deployment({ status }))).toMatchObject({ canStop: false, canStart: false })
  })
})

describe('powerLabel', () => {
  const power = (desired: 'running' | 'stopped', applied: 'running' | 'stopped', reason: 'manual' | 'payment' | 'maintenance' | null = null) =>
    ({ power: { desired, applied, reason } }) as Partial<Deployment>

  it.each([
    [power('running', 'running'), 'Running'],
    [power('stopped', 'running', 'manual'), 'Stopping'],
    [power('stopped', 'stopped', 'manual'), 'Stopped'],
    [power('running', 'stopped'), 'Starting'],
    [power('stopped', 'stopped', 'payment'), 'Stopped (payment)'],
    [power('stopped', 'running', 'payment'), 'Stopping (payment)'],
    [power('stopped', 'stopped', 'maintenance'), 'Stopped (maintenance)'],
  ] as const)('%o reads as %s', (overrides, label) => {
    expect(powerLabel(deployment(overrides))).toBe(label)
  })

  it('reads the power whatever the status', () => {
    expect(powerLabel(deployment({ status: 'error', ...power('stopped', 'stopped', 'manual') }))).toBe('Stopped')
  })
})

describe('deploymentView identity', () => {
  const customTemplate = {
    id: 3,
    product: { id: 9, name: 'Custom user app', slug: 'custom', icon_url: '/api/static/icons/custom.png' },
  } as Deployment['desired_template']

  it('tells two Custom deployments apart by name and icon', () => {
    const arkanoid = deploymentView(
      deployment({ name: 'Arkanoid', desired_template: customTemplate, icon_url: '/api/static/icons/ark.png' }),
    )
    const recipes = deploymentView(deployment({ name: 'Recipes', desired_template: customTemplate, icon_url: null }))
    expect([arkanoid.appName, recipes.appName]).toEqual(['Arkanoid', 'Recipes'])
    expect(arkanoid.iconUrl).toMatch(/icons\/ark\.png$/)
    expect(recipes.iconUrl).toMatch(/icons\/custom\.png$/)
  })

  it('names the product, not the deployment, where the app manages sign-in', () => {
    const view = deploymentView(
      deployment({ name: 'Family photos', auth: { enabled: true, protocol: 'oidc', access: 'anyone' } }),
    )
    expect(view.appName).toBe('Family photos')
    expect(view.signIn).toBe('Managed in Immich')
  })
})

describe('an app that nothing pays for', () => {
  const held = (power: Partial<Deployment['power']>, more: Partial<Deployment> = {}) =>
    deploymentView(deployment({ power: { desired: 'stopped', applied: 'stopped', reason: 'payment', ...power }, ...more }))

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date('2027-01-20T12:00:00Z') })
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it.each([
    ['2027-01-20', { starts_again_at: '2027-02-01' }, 'Stopped until February 1', "This month's free allowance is used up.",
      'Your data is safe, and this app starts again by itself on February 1.', false],
    ['2027-02-01', { starts_again_at: '2027-02-01' }, 'Starts again soon', 'You have a new free allowance.',
      'Your data is safe, and this app starts again by itself soon.', false],
    ['2027-01-20', { can_start_at: '2027-02-01' }, 'Stopped', 'You stopped this app.',
      'You can start it again from February 1, when you get a new free allowance.', false],
    ['2027-02-01', { can_start_at: '2027-02-01' }, 'Stopped', 'You stopped this app.',
      'You have a new free allowance, and can start it again soon.', false],
    ['2027-03-03', { kept_until: '2027-03-03' }, 'Stopped, credit used up', 'Your credit is used up, so this app has stopped for now.',
      'Your data is safe. This app becomes eligible for deletion on March 3, 2027. Would you like to keep it? Let us know.', true],
    ['2027-03-10', { kept_until: '2027-03-03' }, 'Stopped, credit used up', 'Your credit is used up, so this app is stopped.',
      'We kept it until March 3, 2027, and it can now be deleted. Would you like to keep it? Let us know.', true],
  ])('on %s, %o', (today, power, label, title, message, support) => {
    vi.setSystemTime(new Date(`${today}T12:00:00Z`))
    const view = held(power)
    expect(view.status).toEqual({ label, tone: 'waiting', progress: false })
    expect(view.held).toMatchObject({ title, message })
    expect(Boolean(view.held!.support)).toBe(support)
    expect(view).toMatchObject({ canStart: false, canStop: false, canEdit: true, canRemove: true, problem: undefined })
  })

  it('is stopping first, and a failed one needs attention', () => {
    const stopping = held({ applied: 'running', kept_until: '2027-03-03' })
    expect(stopping.status).toMatchObject({ label: 'Stopping', progress: true })
    expect(stopping.held).toBeUndefined()
    const failed = held({ kept_until: '2027-03-03' }, { status: 'error' })
    expect(failed.status.label).toBe('Needs attention')
    expect(failed.held).toBeUndefined()
  })
})
