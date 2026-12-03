import type { Config } from '@docusaurus/types'
import type * as Preset from '@docusaurus/preset-classic'
import appLinks from './src/remark/app-links.mjs'
import catalogPlugin, { stageIcons } from './src/plugins/catalog.mjs'
import { htmlLink, legalColumn, navbarLogo, shared, sharedTheme, supportColumn } from './src/site-config'

// /docs/news redirects to the news site's host; see nginx.conf.
const newsHref = '/docs/news'

const config: Config = {
  ...shared,
  title: 'Freepod Docs',
  tagline: 'Documentation for Freepod',
  staticDirectories: ['static', stageIcons(__dirname)],

  url: 'https://freepod.eu',
  baseUrl: '/docs/',

  presets: [
    [
      'classic',
      {
        // The classic preset's own docs instance serves the developer section;
        // the apps section is a second instance below.
        docs: {
          remarkPlugins: [appLinks],
          path: 'developers',
          routeBasePath: 'developers',
          sidebarPath: './sidebars/developers.ts',
        },
        blog: false,
        theme: {
          customCss: './src/css/custom.css',
        },
      } satisfies Preset.Options,
    ],
  ],

  plugins: [
    catalogPlugin,
    [
      '@docusaurus/plugin-content-docs',
      {
        id: 'apps',
        remarkPlugins: [appLinks],
        path: 'apps',
        routeBasePath: 'apps',
        sidebarPath: './sidebars/apps.ts',
      },
    ],
  ],

  themes: [
    [
      '@easyops-cn/docusaurus-search-local',
      {
        hashed: true,
        indexBlog: false,
        docsRouteBasePath: ['developers', 'apps'],
        docsDir: ['developers', 'apps'],
        language: ['en'],
        searchBarShortcutHint: false,
      },
    ],
  ],

  themeConfig: {
    ...sharedTheme,
    navbar: {
      title: 'Freepod',
      logo: navbarLogo,
      items: [
        { type: 'docSidebar', docsPluginId: 'apps', sidebarId: 'apps', label: 'Using apps', position: 'left' },
        { type: 'docSidebar', sidebarId: 'developers', label: 'Developers', position: 'left' },
        { type: 'html', position: 'left', value: htmlLink('News', newsHref, 'navbar__item navbar__link') },
        { type: 'html', position: 'right', value: htmlLink('Feedback', '/?feedback=1', 'navbar__item navbar__link') },
        { type: 'html', position: 'right', value: htmlLink('Open Freepod', '/', 'navbar__item navbar__link') },
      ],
    },
    footer: {
      style: 'dark',
      links: [
        {
          title: 'Docs',
          items: [
            { label: 'Using apps', to: '/apps' },
            { label: 'Developers', to: '/developers' },
            { html: htmlLink('News', newsHref, 'footer__link-item') },
          ],
        },
        {
          title: 'Freepod',
          items: [
            { html: htmlLink('Home', '/', 'footer__link-item') },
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
