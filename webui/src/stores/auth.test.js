import { describe, it, expect, beforeEach } from 'vitest'
import { setActivePinia, createPinia } from 'pinia'
import { useAuthStore } from './auth.js'

beforeEach(() => {
  sessionStorage.clear()
  setActivePinia(createPinia())
})

describe('store auth', () => {
  it('setKey popola sessionStorage e isAuthenticated', () => {
    const s = useAuthStore()
    expect(s.isAuthenticated).toBe(false)
    s.setKey('k')
    expect(sessionStorage.getItem('tir_tes_api_key')).toBe('k')
    expect(s.isAuthenticated).toBe(true)
  })

  it('logout pulisce store e sessionStorage', () => {
    const s = useAuthStore()
    s.setKey('k')
    s.logout()
    expect(sessionStorage.getItem('tir_tes_api_key')).toBeNull()
    expect(s.isAuthenticated).toBe(false)
  })

  it('legge la chiave gia presente in sessionStorage', () => {
    sessionStorage.setItem('tir_tes_api_key', 'x')
    expect(useAuthStore().isAuthenticated).toBe(true)
  })
})
