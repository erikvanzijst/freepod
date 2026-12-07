import { act, renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { getStoredAuthHeaders, useAuthHeaders } from './useAuthEmail'

const KEY = 'caelus.auth.headers'

afterEach(() => window.localStorage.clear())

describe('useAuthHeaders', () => {
  it('sends the email alone, as a session, so the API resolves the caller by email', () => {
    const { result } = renderHook(() => useAuthHeaders())

    act(() => result.current.setEmail('Alice@Example.com'))

    expect(getStoredAuthHeaders()).toEqual({ 'X-Freepod-Email': 'Alice@Example.com', 'X-Freepod-Credential': 'session', 'X-Freepod-Scope': '*' })
  })

  it('forgets the email when it is cleared', () => {
    const { result } = renderHook(() => useAuthHeaders())

    act(() => result.current.setEmail('alice@example.com'))
    act(() => result.current.setEmail(''))

    expect(getStoredAuthHeaders()).toEqual({})
  })

  it('drops a subject stored by an earlier version', () => {
    window.localStorage.setItem(
      KEY,
      JSON.stringify({ 'X-Freepod-Email': 'bob@example.com', 'X-Freepod-User': 'dev:bob@example.com' }),
    )

    expect(getStoredAuthHeaders()).toEqual({ 'X-Freepod-Email': 'bob@example.com', 'X-Freepod-Credential': 'session', 'X-Freepod-Scope': '*' })
  })

  it('treats a stored entry under the old header name as no email', () => {
    window.localStorage.setItem(KEY, JSON.stringify({ 'X-Auth-Request-Email': 'bob@example.com' }))

    expect(getStoredAuthHeaders()).toEqual({})
  })
})
