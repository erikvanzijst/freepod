import type { Config } from '@docusaurus/types'
import type * as Preset from '@docusaurus/preset-classic'
import appLinks from './src/remark/app-links.mjs'
import {
  htmlLink,
  legalColumn,
  navbarLogo,
  newsDescription,
  newsTitle,
  shared,
  sharedTheme,
  supportColumn,
} from './src/site-config'

// Served on news.<domain>. nginx sends every path this build doesn't have to
// the same path on the main host, so plain relative links reach the app and
// the docs. "/" is the exception: here it is the news front page.
const home = 'https://freepod.eu/'

const config: Config = {
  ...shared,
  title: newsTitle,
  tagline: newsDescription,
  staticDirectories: ['static'],

  url: 'https://news.freepod.eu',
  baseUrl: '/',

  presets: [
    [
      'classic',
      {
        docs: false,
        pages: false,
        blog: {
          remarkPlugins: [appLinks],
          path: 'blog',
          routeBasePath: '/',
          blogTitle: newsTitle,
          blogDescription: newsDescription,
          feedOptions: {
            type: ['rss', 'atom'],
            title: newsTitle,
            description: newsDescription,
          },
          showReadingTime: false,
          onUntruncatedBlogPosts: 'ignore',
        },
        theme: {
          customCss: './src/css/custom.css',
        },
      } satisfies Preset.Options,
    ],
  ],

  themeConfig: {
    ...sharedTheme,
    navbar: {
      title: 'Freepod',
      logo: navbarLogo,
      items: [
        { type: 'html', position: 'left', value: htmlLink('Using apps', '/docs/apps', 'navbar__item navbar__link') },
        { type: 'html', position: 'left', value: htmlLink('Developers', '/docs/developers', 'navbar__item navbar__link') },
        { to: '/', label: 'News', position: 'left', activeBaseRegex: '.*' },
        { type: 'html', position: 'right', value: htmlLink('Feedback', '/?feedback=1', 'navbar__item navbar__link') },
        { type: 'html', position: 'right', value: htmlLink('Open Freepod', home, 'navbar__item navbar__link') },
      ],
    },
    footer: {
      style: 'dark',
      links: [
        {
          title: 'Docs',
          items: [
            { html: htmlLink('Using apps', '/docs/apps', 'footer__link-item') },
            { html: htmlLink('Developers', '/docs/developers', 'footer__link-item') },
            { label: 'News', to: '/' },
          ],
        },
        {
          title: 'Freepod',
          items: [
            { html: htmlLink('Home', home, 'footer__link-item') },
            { html: htmlLink('Developers', '/dev', 'footer__link-item') },
          ],
        },
        legalColumn,
        supportColumn,
      ],
    },
  } satisfies Preset.ThemeConfig,
}

export default config
