import type { ReactNode } from 'react'
import clsx from 'clsx'
import useBaseUrl from '@docusaurus/useBaseUrl'
import { HtmlClassNameProvider, PageMetadata, ThemeClassNames } from '@docusaurus/theme-common'
import BlogLayout from '@theme/BlogLayout'
import BlogListPaginator from '@theme/BlogListPaginator'
import BlogPostItems from '@theme/BlogPostItems'
import BlogListPageStructuredData from '@theme/BlogListPage/StructuredData'
import SearchMetadata from '@theme/SearchMetadata'
import type { Props } from '@theme/BlogListPage'
import styles from './styles.module.css'

function RssIcon() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
      <circle cx="6" cy="18" r="2" fill="currentColor" />
      <path
        d="M4 4a16 16 0 0 1 16 16M4 11a9 9 0 0 1 9 9"
        fill="none"
        stroke="currentColor"
        strokeWidth="2.5"
        strokeLinecap="round"
      />
    </svg>
  )
}

/** The theme's blog post list, headed by the blog's title and a link to subscribe to its feed. */
export default function BlogListPage(props: Props): ReactNode {
  const { metadata, items, sidebar } = props
  const { blogTitle, blogDescription } = metadata
  const rss = useBaseUrl('/rss.xml')
  return (
    <HtmlClassNameProvider
      className={clsx(ThemeClassNames.wrapper.blogPages, ThemeClassNames.page.blogListPage)}
    >
      <PageMetadata title={blogTitle} description={blogDescription} />
      <SearchMetadata tag="blog_posts_list" />
      <BlogListPageStructuredData {...props} />
      <BlogLayout sidebar={sidebar}>
        <header className={styles.header}>
          <h1 className={styles.title}>{blogTitle}</h1>
          <p className={styles.description}>{blogDescription}</p>
          <a className={styles.rss} href={rss}>
            <RssIcon />
            Subscribe via RSS
          </a>
        </header>
        <BlogPostItems items={items} />
        <BlogListPaginator metadata={metadata} />
      </BlogLayout>
    </HtmlClassNameProvider>
  )
}
