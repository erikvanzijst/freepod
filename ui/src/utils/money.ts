/** An amount in euro cents, as on a bill: always two decimals, "€1,234.50" or "−€4.61". */
export function formatCents(cents: number): string {
  const amount = (Math.abs(cents) / 100).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  return `${cents < 0 ? '−' : ''}€${amount}`
}

/** An estimate, without decimals when it is whole euros: "€6" or "€6.50". */
export function formatEstimate(cents: number): string {
  return cents % 100 === 0 ? `€${cents / 100}` : formatCents(cents)
}

/** What someone typed as an amount in euros, in cents; null when it isn't one above zero. */
export function parseEuros(text: string): number | null {
  const match = /^(\d{1,7})(?:[.,](\d{1,2}))?$/.exec(text.trim())
  if (!match) return null
  return Number(match[1]) * 100 + Number((match[2] ?? '').padEnd(2, '0')) || null
}
