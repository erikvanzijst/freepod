import type { AppListing } from './listing'

export function formatReleaseDate(iso: string): string {
  return new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })
}

/** Key/value facts about the listing: version, update date, license, hosting. */
export function listingFacts(listing: AppListing): { label: string; value: string }[] {
  const facts = [
    { label: 'Version', value: listing.version },
    { label: 'Updated', value: listing.updatedAt && formatReleaseDate(listing.updatedAt) },
    { label: 'License', value: listing.license },
    { label: 'Category', value: listing.category },
    { label: 'Hosted in', value: 'European Union' },
  ]
  return facts.filter((fact) => fact.value)
}
