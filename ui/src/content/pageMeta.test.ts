import { describe, expect, it } from 'vitest'
import { appPageMeta, appTitle, legalPageMeta, PAGE_META, renderPageMeta, splitReplaces } from './pageMeta'

describe('appPageMeta', () => {
  it('previews an app page with its tagline and card', () => {
    const meta = appPageMeta(
      { slug: 'immich', name: 'Immich', tagline: 'Your photos.', lead: 'Immich is a photo library.' },
      'assets/og-immich-abc.png',
    )
    expect(meta).toMatchObject({
      path: '/apps/immich',
      file: 'app-immich.html',
      title: 'Immich on Freepod',
      description: 'Immich is a photo library.',
      summary: 'Your photos.',
      image: 'assets/og-immich-abc.png',
    })
    const html = renderPageMeta(meta)
    expect(html).toContain('<meta property="og:url" content="https://freepod.eu/apps/immich" />')
    expect(html).toContain('<meta property="og:image" content="https://freepod.eu/assets/og-immich-abc.png" />')
  })

  it('falls back to a generic line for an app without a tagline', () => {
    const meta = appPageMeta({ slug: 'demo', name: 'Demo & co' }, 'og.png')
    expect(meta.summary).toBe('Demo & co, hosted in Europe on Freepod.')
    expect(meta.description).toBe(meta.summary)
    expect(renderPageMeta(meta)).toContain('<title>Demo &amp; co on Freepod</title>')
  })
})

describe('renderPageMeta', () => {
  it('names the canonical URL', () => {
    expect(renderPageMeta(PAGE_META.apps)).toContain('<link rel="canonical" href="https://freepod.eu/apps" />')
    expect(renderPageMeta(legalPageMeta('terms', 'Terms of Service'))).toContain(
      '<link rel="canonical" href="https://freepod.eu/legal/terms" />',
    )
  })

  it('describes the organization on the home page', () => {
    const html = renderPageMeta(PAGE_META.home)
    expect(html).toContain('<script type="application/ld+json">{"@context":"https://schema.org","@type":"Organization"')
    expect(html).toContain('"sameAs":["https://github.com/erikvanzijst/freepod"]')
  })

  it("describes an app as software, and no value can close the script", () => {
    const meta = appPageMeta({ slug: 'demo', name: '</script><b>', category: 'Files', lead: 'A demo.' }, 'og.png')
    const html = renderPageMeta(meta)
    const json = html.match(/<script type="application\/ld\+json">(.*)<\/script>/)![1]
    expect(json).not.toContain('<')
    expect(JSON.parse(json)).toMatchObject({
      '@type': 'SoftwareApplication',
      name: '</script><b>',
      url: 'https://freepod.eu/apps/demo',
      applicationCategory: 'Files',
      operatingSystem: 'Web',
    })
  })
})

describe('app titles', () => {
  it('name what the app is an alternative to', () => {
    expect(appTitle('Immich', splitReplaces('Google Photos · iCloud Photos'))).toBe(
      'Immich: a private alternative to Google Photos',
    )
    expect(appTitle('Demo', [])).toBe('Demo on Freepod')
  })

  it('lead the description with every service it replaces', () => {
    const meta = appPageMeta(
      { slug: 'nextcloud', name: 'Nextcloud', lead: 'Files.', replaces: 'Google Drive · Dropbox · Microsoft 365' },
      'og.png',
    )
    expect(meta.title).toBe('Nextcloud: a private alternative to Google Drive')
    expect(meta.description).toBe(
      'A private alternative to Google Drive, Dropbox and Microsoft 365, hosted in the EU. Files.',
    )
  })
})
