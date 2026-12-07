import { describe, it, expect, beforeEach, vi } from 'vitest'
import { setActivePinia, createPinia } from 'pinia'
import { createRouter, createMemoryHistory } from 'vue-router'
import { api, setUnauthorizedHandler } from './client.js'
import { gestisci401 } from './auth401.js'
import { useAuthStore } from '../stores/auth.js'

const risposta401 = () => {
  api.defaults.adapter = async (config) =>
    Promise.reject(Object.assign(new Error('401'), {
      isAxiosError: true, config, response: { status: 401, data: {}, headers: {}, config },
    }))
}

let router
beforeEach(async () => {
  sessionStorage.clear()
  setActivePinia(createPinia())
  router = createRouter({
    history: createMemoryHistory(),
    routes: ['/login', '/casi'].map((path) => ({ path, component: { template: '<i/>' } })),
  })
  risposta401()
})

describe('interceptor 401', () => {
  it('chiama il handler registrato', async () => {
    const h = vi.fn()
    setUnauthorizedHandler(h)
    await expect(api.get('/cases')).rejects.toBeDefined()
    expect(h).toHaveBeenCalledOnce()
  })

  it('logout e redirect a /login', async () => {
    const auth = useAuthStore()
    auth.setKey('vecchia')
    await router.push('/casi')
    setUnauthorizedHandler(gestisci401(router, auth))
    await expect(api.get('/cases')).rejects.toBeDefined()
    await vi.waitFor(() => expect(router.currentRoute.value.path).toBe('/login'))
    expect(auth.isAuthenticated).toBe(false)
    expect(router.currentRoute.value.path).toBe('/login')
  })

  it('non cicla se gia su /login', async () => {
    const auth = useAuthStore()
    await router.push('/login')
    const push = vi.spyOn(router, 'push')
    setUnauthorizedHandler(gestisci401(router, auth))
    await expect(api.get('/health')).rejects.toBeDefined()
    expect(push).not.toHaveBeenCalled()
    expect(router.currentRoute.value.path).toBe('/login')
  })
})
