import { describe, expect, it } from 'vitest'
import indexHtml from '../../index.html?raw'
import { renderAppsStaticPage, renderAppStaticPage, replaceStaticPage } from './appStaticPage'

const app = {
  slug: 'demo',
  name: 'Demo & Co',
  tagline: 'A demo.',
  paragraphs: ['First <b>paragraph</b>.', 'Second paragraph.'],
  category: 'Files',
  replaces: 'Google Drive · Dropbox',
  license: 'AGPL-3.0',
  features: [{ title: 'Sync', body: 'Keeps a folder in sync.' }],
  links: [{ label: 'Website', href: 'https://example.com/?a=1&b=2' }],
}

describe('renderAppStaticPage', () => {
  const page = renderAppStaticPage(app, true)

  it('carries the listing text, escaped', () => {
    expect(page).toContain('<h1>Demo &amp; Co on Freepod</h1>')
    expect(page).toContain('<p>First &lt;b&gt;paragraph&lt;/b&gt;.</p>')
    expect(page).toContain('<p>Second paragraph.</p>')
    expect(page).toContain('Replaces: Google Drive · Dropbox')
    expect(page).toContain('<li><strong>Sync</strong>: Keeps a folder in sync.</li>')
    expect(page).toContain('<a href="https://example.com/?a=1&amp;b=2">Website</a>')
  })

  it('links Freepod, and the guide only when there is one', () => {
    expect(page).toContain('href="https://freepod.eu/"')
    expect(page).toContain('href="https://freepod.eu/docs/apps/products/demo"')
    expect(renderAppStaticPage(app, false)).not.toContain('/docs/apps/products/demo')
  })

  it('leaves out what the catalog does not have', () => {
    const bare = renderAppStaticPage({ slug: 'bare', name: 'Bare' }, false)
    expect(bare).not.toContain('<h2>Features</h2>')
    expect(bare).not.toContain('<h2>Links</h2>')
    expect(bare).not.toContain('Replaces:')
  })
})

describe('replaceStaticPage', () => {
  it("replaces index.html's static page and nothing else", () => {
    const html = replaceStaticPage(indexHtml, '<main class="static-page">app</main>')
    expect(html).toContain('<main class="static-page">app</main>')
    expect(html).not.toContain('two separate uses')
    expect(html).toContain('<div id="root">')
    expect(html).toContain('src="/src/main.tsx"')
  })

  it('fails without a static page', () => {
    expect(() => replaceStaticPage('<html></html>', 'x')).toThrow(/static-page/)
  })
})

describe('renderAppsStaticPage', () => {
  it('lists every app with what it replaces', () => {
    const page = renderAppsStaticPage([app, { slug: 'bare', name: 'Bare' }])
    expect(page).toContain('<h1>Apps on Freepod</h1>')
    expect(page).toContain(
      '<li><a href="https://freepod.eu/apps/demo">Demo &amp; Co</a>: A demo. Replaces Google Drive · Dropbox.</li>',
    )
    expect(page).toContain('<li><a href="https://freepod.eu/apps/bare">Bare</a></li>')
  })
})
