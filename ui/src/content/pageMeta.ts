/**
 * Per-page link-preview metadata (Open Graph / Twitter cards).
 *
 * Crawlers don't run JavaScript, so these tags must be in the HTML nginx
 * serves for each path. The `pageMeta` Vite plugin renders `/` into
 * index.html and emits one extra HTML file per other path here (`dev.html`
 * for `/dev`) and per catalog app (`app-immich.html` for `/apps/immich`),
 * which nginx maps to that path.
 */

export interface PageMeta {
  /** Served path; also the og:url. */
  path: string
  /** Built HTML file nginx serves for `path`. */
  file: string
  title: string
  /** `<meta name="description">`, for search results. */
  description: string
  /** Shorter card text for og:/twitter:description. */
  summary: string
  /**
   * Path of the card image: under `public/`, rendered from `og/<name>.html` by
   * `og/generate.sh`, or a build asset for an app page (`og/apps.ts`).
   */
  image: string
  /** schema.org objects, each rendered as a JSON-LD script. */
  jsonLd?: object[]
}

export const SITE_URL = 'https://freepod.eu'
const REPO_URL = 'https://github.com/erikvanzijst/freepod'

const ORGANIZATION = {
  '@type': 'Organization',
  '@id': `${SITE_URL}/#organization`,
  name: 'Freepod',
  url: `${SITE_URL}/`,
  logo: `${SITE_URL}/caelus.svg`,
  email: 'support@freepod.eu',
  sameAs: [REPO_URL],
}

export const PAGE_META: Record<'home' | 'dev' | 'apps', PageMeta> = {
  home: {
    path: '/',
    file: 'index.html',
    title: 'Freepod — Your digital life, in a cloud you control.',
    description:
      'Private alternatives to the cloud services you use every day, hosted in the EU with no ads or tracking. Developers: deploy your own apps with the freepod CLI.',
    summary:
      'Private alternatives for your photos, files, passwords and chats, each in a pod of your own. Hosted in the EU.',
    image: 'og-image-v2.png',
    jsonLd: [
      { '@context': 'https://schema.org', ...ORGANIZATION },
      { '@context': 'https://schema.org', '@type': 'WebSite', name: 'Freepod', url: `${SITE_URL}/` },
    ],
  },
  dev: {
    path: '/dev',
    file: 'dev.html',
    title: 'Freepod for developers — Agentic and artisanal hosting.',
    description:
      'Deploy your own apps to the European cloud with one command, by hand or with your coding agent. Any stack, with Postgres, object storage and sign-in built in.',
    summary:
      'Ship your own apps with one command, by hand or with your coding agent. Any stack, Postgres, object storage and sign-in included. Hosted in Europe.',
    image: 'og-image-dev-v2.png',
  },
  apps: {
    path: '/apps',
    file: 'apps.html',
    title: 'Apps on Freepod — Private alternatives to Google Photos, Dropbox, Slack and more',
    description:
      'Open-source alternatives to Google Photos, Google Drive, Dropbox, 1Password, Slack, Notion and Jira, each running as your own private instance, hosted in the EU with no ads or tracking.',
    summary: 'Private, open-source alternatives to the cloud services you use every day. Hosted in the EU.',
    image: 'og-image-v2.png',
  },
}

/** A legal document's page at `/legal/<slug>`, served from `legal-<slug>.html`. */
export function legalPageMeta(slug: string, title: string): PageMeta {
  return {
    path: `/legal/${slug}`,
    file: `legal-${slug}.html`,
    title: `${title} · Freepod`,
    description: `Freepod's ${title}.`,
    summary: `Freepod's ${title}.`,
    image: PAGE_META.home.image,
  }
}

/** The services a catalog `replaces:` line names, such as "Google Photos · iCloud Photos". */
export function splitReplaces(replaces: string | undefined): string[] {
  return replaces?.split('·').map((s) => s.trim()).filter(Boolean) ?? []
}

/** An app page's title: what it is an alternative to, for people searching for one. */
export function appTitle(name: string, replaces: string[]): string {
  return replaces.length > 0 ? `${name}: a private alternative to ${replaces[0]}` : `${name} on Freepod`
}

const listOf = (items: string[]) =>
  items.length > 1 ? `${items.slice(0, -1).join(', ')} and ${items.at(-1)}` : (items[0] ?? '')

/** The fields of a catalog app that its page's link preview shows. */
export interface AppMetaSource {
  slug: string
  name: string
  tagline?: string
  /** The description's first paragraph. */
  lead?: string
  category?: string
  license?: string
  replaces?: string
}

/**
 * Link-preview metadata for one catalog app's page at `/apps/<slug>`, served
 * from `app-<slug>.html`. The card text is the tagline, and search results get
 * the description's first paragraph.
 */
export function appPageMeta(app: AppMetaSource, image: string): PageMeta {
  const summary = app.tagline ?? `${app.name}, hosted in Europe on Freepod.`
  const replaces = splitReplaces(app.replaces)
  const lead = app.lead ?? summary
  return {
    path: `/apps/${app.slug}`,
    file: `app-${app.slug}.html`,
    title: appTitle(app.name, replaces),
    description:
      replaces.length > 0 ? `A private alternative to ${listOf(replaces)}, hosted in the EU. ${lead}` : lead,
    summary,
    image,
    jsonLd: [
      {
        '@context': 'https://schema.org',
        '@type': 'SoftwareApplication',
        name: app.name,
        url: `${SITE_URL}/apps/${app.slug}`,
        description: app.lead ?? summary,
        image: `${SITE_URL}/${image}`,
        applicationCategory: app.category,
        operatingSystem: 'Web',
        license: app.license,
        provider: { '@id': ORGANIZATION['@id'], '@type': 'Organization', name: 'Freepod' },
      },
    ],
  }
}

const escape = (value: string) =>
  value.replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;')

/** The `<title>` and preview `<meta>` tags for one page. */
export function renderPageMeta(meta: PageMeta): string {
  const url = `${SITE_URL}${meta.path}`
  const image = `${SITE_URL}/${meta.image}`
  const title = escape(meta.title)
  const summary = escape(meta.summary)
  return [
    `<title>${title}</title>`,
    `<meta name="description" content="${escape(meta.description)}" />`,
    `<link rel="canonical" href="${url}" />`,
    '',
    '<!-- Open Graph (Facebook, LinkedIn, Slack, Discord, iMessage, WhatsApp) -->',
    '<meta property="og:type" content="website" />',
    `<meta property="og:url" content="${url}" />`,
    '<meta property="og:site_name" content="Freepod" />',
    `<meta property="og:title" content="${title}" />`,
    `<meta property="og:description" content="${summary}" />`,
    `<meta property="og:image" content="${image}" />`,
    '<meta property="og:image:width" content="1200" />',
    '<meta property="og:image:height" content="630" />',
    `<meta property="og:image:alt" content="${title}" />`,
    '<meta property="og:locale" content="en_US" />',
    '',
    '<!-- Twitter / X Card -->',
    '<meta name="twitter:card" content="summary_large_image" />',
    `<meta name="twitter:title" content="${title}" />`,
    `<meta name="twitter:description" content="${summary}" />`,
    `<meta name="twitter:image" content="${image}" />`,
    `<meta name="twitter:image:alt" content="${title}" />`,
    ...(meta.jsonLd ?? []).map(
      // "<" escaped so no value can close the script element.
      (data) => `<script type="application/ld+json">${JSON.stringify(data).replace(/</g, '\\u003c')}</script>`,
    ),
  ]
    .map((line) => (line ? `    ${line}` : ''))
    .join('\n')
}
