import { describe, it, expect, beforeEach, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createRouter, createMemoryHistory } from 'vue-router'
import { Quasar } from 'quasar'
import LoginView from './LoginView.vue'
import { client } from '../api/client.js'
import { useAuthStore } from '../stores/auth.js'

let router, pinia
async function monta() {
  pinia = createPinia()
  setActivePinia(pinia)
  router = createRouter({
    history: createMemoryHistory(),
    routes: ['/login', '/casi'].map((path) => ({ path, component: { template: '<i/>' } })),
  })
  router.push('/login')
  await router.isReady()
  return mount(LoginView, { global: { plugins: [[Quasar, {}], pinia, router] } })
}
async function invia(w, chiave) {
  await w.find('input').setValue(chiave)
  await w.find('form').trigger('submit')
  await flushPromises()
}

beforeEach(() => sessionStorage.clear())

describe('LoginView', () => {
  it('su 200: setKey e redirect a /casi', async () => {
    const h = vi.spyOn(client, 'health').mockResolvedValue({ status: 'ok' })
    const w = await monta()
    await invia(w, 'buona')
    expect(h).toHaveBeenCalledWith('buona')
    expect(useAuthStore().isAuthenticated).toBe(true)
    expect(sessionStorage.getItem('tir_tes_api_key')).toBe('buona')
    expect(router.currentRoute.value.path).toBe('/casi')
  })

  it('su 401: mostra errore e non salva la chiave', async () => {
    vi.spyOn(client, 'health').mockRejectedValue({ response: { status: 401 } })
    const w = await monta()
    await invia(w, 'sbagliata')
    expect(useAuthStore().isAuthenticated).toBe(false)
    expect(sessionStorage.getItem('tir_tes_api_key')).toBeNull()
    expect(w.text()).toContain('Chiave non valida')
    expect(router.currentRoute.value.path).toBe('/login')
  })

  it('su errore di rete: messaggio diverso, nessuna chiave', async () => {
    vi.spyOn(client, 'health').mockRejectedValue(new Error('Network Error'))
    const w = await monta()
    await invia(w, 'x')
    expect(w.text()).toContain('Server non raggiungibile')
    expect(useAuthStore().isAuthenticated).toBe(false)
  })
})
