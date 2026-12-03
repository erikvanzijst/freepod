import { SITE_URL } from './pageMeta'

/** The fields of a catalog app that its page's static content shows. */
export interface AppStaticSource {
  slug: string
  name: string
  tagline?: string
  paragraphs?: string[]
  category?: string
  replaces?: string
  license?: string
  features?: { title: string; body: string }[]
  links?: { label: string; href: string }[]
}

const escape = (value: string) =>
  value.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')

const link = (href: string, label: string) => `<a href="${escape(href)}">${escape(label)}</a>`

/**
 * An app page's content for clients that don't run JavaScript, in place of
 * index.html's general static page: the listing's text from the catalog.
 * `guide` says whether the docs site has a page for the app.
 */
export function renderAppStaticPage(app: AppStaticSource, guide: boolean): string {
  const name = escape(app.name)
  const facts = [
    app.category && `Category: ${escape(app.category)}`,
    app.replaces && `Replaces: ${escape(app.replaces)}`,
    app.license && `License: ${escape(app.license)}`,
  ].filter(Boolean)
  const lines = [
    '<main class="static-page">',
    `<h1>${name} on Freepod</h1>`,
    app.tagline && `<p><strong>${escape(app.tagline)}</strong></p>`,
    ...(app.paragraphs ?? []).map((paragraph) => `<p>${escape(paragraph)}</p>`),
    facts.length > 0 && `<p>${facts.join('. ')}.</p>`,
  ]
  if (app.features?.length) {
    lines.push(
      '<h2>Features</h2>',
      '<ul>',
      ...app.features.map((f) => `<li><strong>${escape(f.title)}</strong>: ${escape(f.body)}</li>`),
      '</ul>',
    )
  }
  lines.push(
    `<h2>Get ${name}</h2>`,
    `<p>Freepod runs ${name} for you as your own private instance, hosted in the EU, and keeps it up to date. ` +
      `Create a Freepod account at ${link(`${SITE_URL}/`, 'freepod.eu')}, then launch ${name} from this page.` +
      (guide ? ` See the ${link(`${SITE_URL}/docs/apps/products/${app.slug}`, `${app.name} guide`)}.` : '') +
      '</p>',
  )
  if (app.links?.length) {
    lines.push(
      '<h2>Links</h2>',
      '<ul>',
      ...app.links.map((l) => `<li>${link(l.href, l.label)}</li>`),
      '</ul>',
    )
  }
  lines.push(`<p>${link(`${SITE_URL}/apps`, 'All apps on Freepod')}</p>`, '</main>')
  return lines.filter(Boolean).join('\n')
}

/** The app gallery's content for clients that don't run JavaScript: every app, with what it replaces. */
export function renderAppsStaticPage(apps: AppStaticSource[]): string {
  return [
    '<main class="static-page">',
    '<h1>Apps on Freepod</h1>',
    '<p>Private, open-source alternatives to the cloud services you use every day. Each app runs as your own private instance, hosted in the EU, with no ads or tracking, and Freepod installs, runs and updates it for you.</p>',
    '<ul>',
    ...apps.map((app) => {
      const details = [app.tagline && escape(app.tagline), app.replaces && `Replaces ${escape(app.replaces)}.`]
      const text = details.filter(Boolean).join(' ')
      return `<li>${link(`${SITE_URL}/apps/${app.slug}`, app.name)}${text ? `: ${text}` : ''}</li>`
    }),
    '</ul>',
    `<p>Create a Freepod account at ${link(`${SITE_URL}/`, 'freepod.eu')} to launch any of them. See ${link(`${SITE_URL}/docs/apps`, 'Using apps')} in the docs.</p>`,
    '</main>',
  ].join('\n')
}

const STATIC_PAGE = /<main class="static-page">[\s\S]*?<\/main>/

/** `html` with its static page replaced by `page`. */
export function replaceStaticPage(html: string, page: string): string {
  if (!STATIC_PAGE.test(html)) throw new Error('no <main class="static-page"> to replace')
  return html.replace(STATIC_PAGE, () => page)
}
