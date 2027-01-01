import { describe, expect, it } from 'vitest'
import { formatCents, formatEstimate, parseEuros } from './money'

describe('money', () => {
  it.each([[0, '€0.00'], [58, '€0.58'], [123450, '€1,234.50'], [-461, '−€4.61']])('formats %i cents', (cents, text) => {
    expect(formatCents(cents)).toBe(text)
  })

  it.each([[600, '€6'], [650, '€6.50']])('formats an estimate of %i cents', (cents, text) => {
    expect(formatEstimate(cents)).toBe(text)
  })

  it.each([['5', 500], [' 5.00 ', 500], ['5,5', 550], ['0.07', 7], ['0', null], ['', null], ['-5', null], ['5.001', null], ['five', null]])(
    'reads "%s"',
    (text, cents) => {
      expect(parseEuros(text)).toBe(cents)
    },
  )
})
