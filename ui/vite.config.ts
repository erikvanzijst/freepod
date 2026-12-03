/// <reference types="vitest" />
import { readdirSync, readFileSync } from 'node:fs'
import { defineConfig, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import { LEGAL_FILES, LEGAL_TITLES } from './src/content/legal/files'
import { appPageMeta, legalPageMeta, PAGE_META, renderPageMeta, SITE_URL } from './src/content/pageMeta'
import { readCatalogApps, renderAppCard } from './og/apps'
import { renderAppsStaticPage, renderAppStaticPage, replaceStaticPage } from './src/content/appStaticPage'

/** Publishes each legal document's markdown source at /legal/<slug>.md. */
function legalMarkdown(): Plugin {
  return {
    name: 'legal-markdown',
    apply: 'build',
    generateBundle() {
      for (const [slug, file] of Object.entries(LEGAL_FILES)) {
        this.emitFile({
          type: 'asset',
          fileName: `legal/${slug}.md`,
          source: readFileSync(new URL(`./src/content/legal/${file}`, import.meta.url)),
        })
      }
    },
  }
}

/**
 * RFC 9116 security.txt. Expires is a required field, so it is stamped one
 * year past the build rather than committed as a date that silently lapses.
 */
function securityTxt(): Plugin {
  return {
    name: 'security-txt',
    apply: 'build',
    generateBundle() {
      const expires = new Date()
      expires.setUTCFullYear(expires.getUTCFullYear() + 1)
      expires.setUTCDate(expires.getUTCDate() - 1)
      this.emitFile({
        type: 'asset',
        fileName: '.well-known/security.txt',
        source: [
          'Contact: mailto:security@freepod.eu',
          `Expires: ${expires.toISOString().replace(/\.\d{3}Z$/, 'Z')}`,
          'Preferred-Languages: en',
          'Canonical: https://freepod.eu/.well-known/security.txt',
          '',
        ].join('\n'),
      })
    },
  }
}

/**
 * Renders each page's title and link-preview tags into its own HTML file:
 * `/` into index.html, and a copy of the built index.html per other page
 * (dev.html, apps.html, legal-<slug>.html) and per catalog app
 * (app-<slug>.html, with a card image rendered from the catalog), which nginx
 * serves for that path. Crawlers don't run JS,
 * so the gallery and each app's page also carry the catalog's text in place of
 * the general static page.
 */
function pageMeta(): Plugin {
  const placeholder = '<!--page-meta-->'
  const home = renderPageMeta(PAGE_META.home)
  return {
    name: 'page-meta',
    enforce: 'post',
    transformIndexHtml(html) {
      if (!html.includes(placeholder)) throw new Error(`index.html lacks ${placeholder}`)
      return html.replace(placeholder, home.trimStart())
    },
    async generateBundle(_, bundle) {
      const index = bundle['index.html']
      if (!index || index.type !== 'asset') throw new Error('page-meta: no index.html in the bundle')
      const html = String(index.source)
      if (!html.includes(home.trimStart())) throw new Error('page-meta: built index.html lost its tags')
      const apps = readCatalogApps()
      const pages = [
        { meta: PAGE_META.dev, body: html },
        { meta: PAGE_META.apps, body: replaceStaticPage(html, renderAppsStaticPage(apps)) },
        ...Object.entries(LEGAL_TITLES).map(([slug, title]) => ({ meta: legalPageMeta(slug, title), body: html })),
      ]
      for (const app of apps) {
        // Hashed like any asset, so nginx can cache it as immutable.
        const card = this.emitFile({ type: 'asset', name: `og-${app.slug}.png`, source: await renderAppCard(app) })
        pages.push({
          meta: appPageMeta(app, this.getFileName(card)),
          body: replaceStaticPage(html, renderAppStaticPage(app, appDocs.includes(app.slug))),
        })
      }
      for (const { meta, body } of pages) {
        this.emitFile({
          type: 'asset',
          fileName: meta.file,
          source: body.replace(home.trimStart(), renderPageMeta(meta).trimStart()),
        })
      }
    },
  }
}

/** sitemap.xml of the public pages; robots.txt names it next to the docs and news sitemaps. */
function sitemap(): Plugin {
  return {
    name: 'sitemap',
    apply: 'build',
    generateBundle() {
      const paths = [
        ...Object.values(PAGE_META).map((meta) => meta.path),
        ...readCatalogApps().map((app) => `/apps/${app.slug}`),
        ...Object.keys(LEGAL_FILES).map((slug) => `/legal/${slug}`),
      ]
      this.emitFile({
        type: 'asset',
        fileName: 'sitemap.xml',
        source: [
          '<?xml version="1.0" encoding="UTF-8"?>',
          '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
          ...paths.map((path) => `  <url><loc>${SITE_URL}${path}</loc></url>`),
          '</urlset>',
          '',
        ].join('\n'),
      })
    },
  }
}

/** Slugs of the apps with a page in the docs site, so app pages link only to docs that exist. */
const appDocs = readdirSync(new URL('./docs/apps/products', import.meta.url))
  .filter((file) => file.endsWith('.mdx'))
  .map((file) => file.slice(0, -'.mdx'.length))

export default defineConfig({
  plugins: [react(), legalMarkdown(), securityTxt(), pageMeta(), sitemap()],
  define: {
    __APP_DOCS__: JSON.stringify(appDocs),
  },
  server: {
    host: '0.0.0.0',
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
      },
    },
  },
  test: {
    globals: true,
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
  },
})
