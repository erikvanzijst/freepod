const UNITS: [string, number, number][] = [
  ['TB', 1024 ** 4, 1],
  ['GB', 1024 ** 3, 1],
  ['MB', 1024 ** 2, 0],
  ['KB', 1024, 0],
]

/** A size to read: "8.1 GB", "10 GB", "300 MB". */
export function formatBytes(bytes: number): string {
  const unit = UNITS.find(([, size]) => bytes >= size)
  if (!unit) return `${bytes} B`
  const [name, size, decimals] = unit
  return `${(bytes / size).toFixed(decimals).replace(/\.0$/, '')} ${name}`
}

/** What is used of a limit, with the unit once if both have the same: "8.1 of 10 GB". */
export function formatBytesOf(used: number, limit: number): string {
  const [amount, unit] = formatBytes(used).split(' ')
  const total = formatBytes(limit)
  return total.endsWith(` ${unit}`) ? `${amount} of ${total}` : `${amount} ${unit} of ${total}`
}
