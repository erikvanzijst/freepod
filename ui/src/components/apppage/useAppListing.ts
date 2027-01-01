import { useQuery } from '@tanstack/react-query'
import { resolveApiPath } from '../../api/client'
import { getProductListing, listReleases } from '../../api/endpoints'
import { useListedProducts } from '../landing/useLandingProducts'
import { appHref } from './appHref'
import type { AppListing } from './listing'
import { splitReplaces } from '../../content/pageMeta'

const STALE = 5 * 60 * 1000

/**
 * The listing for `/apps/:slug`, assembled from the product, its store
 * listing and its releases. `listing` is null while products load or
 * when no product the user can see has this slug. Unlisted products resolve
 * too: the storefront hides them, a direct link does not. `visibility` says
 * which kind it is.
 */
export function useAppListing(slug: string | undefined) {
  const products = useListedProducts()
  const product = products.data?.find((p) => appHref(p) === `/apps/${slug}`)
  const enabled = product !== undefined

  const content = useQuery({
    queryKey: ['product-listing', product?.id],
    queryFn: () => getProductListing(product!.id),
    enabled,
    staleTime: STALE,
  })
  const releases = useQuery({
    queryKey: ['product-releases', product?.id],
    queryFn: () => listReleases(product!.id),
    enabled,
    staleTime: STALE,
  })

  if (!product) return { listing: null, loading: products.isLoading, visibility: undefined }

  const listing: AppListing = {
    id: product.id,
    slug: slug ?? '',
    name: product.name,
    tagline: product.tagline ?? '',
    description: product.description ?? '',
    category: product.category ?? '',
    replaces: splitReplaces(product.replaces ?? undefined),
    iconUrl: product.iconUrl ? resolveApiPath(product.iconUrl) : null,
    version: content.data?.version ?? '',
    updatedAt: content.data?.version_available_at ?? '',
    license: content.data?.license ?? '',
    typicalCostCents: product.typicalCostCents,
    features: content.data?.features ?? [],
    links: content.data?.links ?? [],
    screenshots: (content.data?.screenshots ?? []).map((shot) => ({
      thumbnailUrl: resolveApiPath(shot.thumbnail_url),
      url: resolveApiPath(shot.url),
      caption: shot.caption,
      form: shot.form,
      credit: shot.credit,
    })),
    releases: (releases.data ?? []).map((r) => ({ version: r.version, notes: r.notes, availableAt: r.available_at ?? null })),
  }
  return {
    listing,
    loading: content.isLoading || releases.isLoading,
    visibility: product.visibility,
  }
}
