import { themes as prismThemes } from 'prism-react-renderer'
import type { Config } from '@docusaurus/types'
import type * as Preset from '@docusaurus/preset-classic'

type FooterColumn = NonNullable<Preset.ThemeConfig['footer']>['links'][number]

/** What the docs site (docusaurus.config.ts) and the news site (docusaurus.news.config.ts) share. */
export const shared = {
  favicon: 'img/freepod.svg',
  clientModules: ['./src/fonts.ts'],
  trailingSlash: false,
  onBrokenLinks: 'throw',
  onBrokenAnchors: 'throw',
  markdown: {
    // .md is plain CommonMark (the generated CLI reference relies on it); .mdx for components.
    format: 'detect',
    hooks: { onBrokenMarkdownLinks: 'throw' },
  },
  i18n: {
    defaultLocale: 'en',
    locales: ['en'],
    localeConfigs: { en: { htmlLang: 'en-US' } },
  },
} satisfies Partial<Config>

export const sharedTheme = {
  image: 'img/freepod.svg',
  colorMode: {
    defaultMode: 'dark',
    respectPrefersColorScheme: true,
  },
  prism: {
    theme: prismThemes.github,
    darkTheme: prismThemes.dracula,
    additionalLanguages: ['bash', 'json', 'python', 'go', 'yaml', 'docker'],
  },
} satisfies Preset.ThemeConfig

export const navbarLogo = { alt: 'Freepod', src: 'img/freepod.svg' }

export const newsTitle = 'Freepod News'
export const newsDescription = 'Releases and other noteworthy changes on Freepod.'

/** A plain link, which leaves the Docusaurus router: the page is served by another site or host. */
export function htmlLink(label: string, href: string, className: string): string {
  return `<a class="${className}" href="${href}">${label}</a>`
}

export const legalColumn: FooterColumn = {
  title: 'Legal',
  items: [
    { html: htmlLink('Terms of Service', '/legal/terms', 'footer__link-item') },
    { html: htmlLink('Privacy Policy', '/legal/privacy', 'footer__link-item') },
    { html: htmlLink('Acceptable Use Policy', '/legal/aup', 'footer__link-item') },
    { html: htmlLink('Data Processing Agreement', '/legal/dpa', 'footer__link-item') },
  ],
}

export const supportColumn: FooterColumn = {
  title: 'Support',
  items: [{ label: 'support@freepod.eu', href: 'mailto:support@freepod.eu' }],
}
