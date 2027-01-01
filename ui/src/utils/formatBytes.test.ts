import { describe, expect, it } from 'vitest'
import { formatBytes, formatBytesOf } from './formatBytes'

const MB = 1024 ** 2
const GB = 1024 ** 3

describe('formatBytes', () => {
  it.each([
    [0, '0 B'],
    [64 * 1024, '64 KB'],
    [300 * MB, '300 MB'],
    [8.1 * GB, '8.1 GB'],
    [10 * GB, '10 GB'],
    [1024 * GB, '1 TB'],
  ])('writes %d as %s', (bytes, text) => expect(formatBytes(bytes)).toBe(text))
})

describe('formatBytesOf', () => {
  it('shows a shared unit once', () => expect(formatBytesOf(8.1 * GB, 10 * GB)).toBe('8.1 of 10 GB'))
  it('shows both units when they differ', () => expect(formatBytesOf(300 * MB, GB)).toBe('300 MB of 1 GB'))
})
