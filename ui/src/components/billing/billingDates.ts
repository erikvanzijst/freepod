import { parseUtc } from '../../utils/formatDate'

const inUtc = (options: Intl.DateTimeFormatOptions) => (date: Date) =>
  date.toLocaleString('en-US', { timeZone: 'UTC', ...options })

const month = inUtc({ month: 'long' })
const monthAndYear = inUtc({ month: 'long', year: 'numeric' })
const day = inUtc({ month: 'long', day: 'numeric' })
const fullDay = inUtc({ month: 'long', day: 'numeric', year: 'numeric' })
const time = inUtc({ hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })

/** The last moment of the month that a period ends. */
const lastMoment = (periodEnd: string) => new Date(parseUtc(periodEnd).getTime() - 1)

export const monthName = (iso: string) => month(parseUtc(iso))
export const dayName = (iso: string) => day(parseUtc(iso))
export const dayAndYear = (iso: string) => fullDay(parseUtc(iso))
export const dayAndTime = (iso: string) => `${day(parseUtc(iso))}, ${time(parseUtc(iso))} UTC`
export const billedMonth = (periodEnd: string) => month(lastMoment(periodEnd))
export const billedMonthAndYear = (periodEnd: string) => monthAndYear(lastMoment(periodEnd))
