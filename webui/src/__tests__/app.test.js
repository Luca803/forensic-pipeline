import { describe, it, expect, beforeEach, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createRouter, createMemoryHistory } from 'vue-router'
import { Quasar } from 'quasar'
import App from '../App.vue'
import { routes } from '../router.js'
import { useCasoStore } from '../stores/caso.js'
import { useJobStore } from '../stores/job.js'

describe('App', () => {
  beforeEach(() => vi.restoreAllMocks())

  it('rende un router-view', async () => {
    const router = createRouter({ history: createMemoryHistory(), routes })
    router.push('/login')
    await router.isReady()
    const w = mount(App, { global: { plugins: [[Quasar, {}], createPinia(), router] } })
    expect(w.findComponent({ name: 'RouterView' }).exists()).toBe(true)
  })

  it('header: nascosto sul login, e «Casi» naviga alla lista casi', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/login', name: 'login', component: { template: '<div/>' } },
        { path: '/risultati', name: 'risultati', component: { template: '<div/>' } },
        { path: '/casi', name: 'casi', component: { template: '<div/>' } },
      ],
    })
    // Sul login l'header non c'è.
    router.push('/login')
    await router.isReady()
    let w = mount(App, { global: { plugins: [[Quasar, {}], pinia, router] } })
    expect(w.find('[data-testid="nav-casi"]').exists()).toBe(false)
    // Su una vista interna l'header c'è e «Casi» porta ai casi.
    router.push('/risultati')
    await flushPromises()
    w = mount(App, { global: { plugins: [[Quasar, {}], pinia, router] } })
    const btn = w.find('[data-testid="nav-casi"]')
    expect(btn.exists()).toBe(true)
    await btn.trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.name).toBe('casi')
  })

  it('cattura @avvia dalla vista, avvia il job e naviga a esecuzione', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    useCasoStore().corrente = { case_id: 'c1' }
    const avvia = vi.spyOn(useJobStore(), 'avvia').mockResolvedValue({ job_id: 'j' })

    // Vista finta che emette `avvia` appena montata (come fa ApriConfigView).
    const Emittente = {
      emits: ['avvia'],
      mounted() {
        this.$emit('avvia', { input_path: '/x.E01', config: { a: 1 } })
      },
      template: '<div/>',
    }
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/apri', name: 'apri', component: Emittente },
        { path: '/esecuzione', name: 'esecuzione', component: { template: '<div/>' } },
      ],
    })
    router.push('/apri')
    await router.isReady()
    mount(App, { global: { plugins: [[Quasar, {}], pinia, router] } })
    await flushPromises()

    expect(avvia).toHaveBeenCalledWith('c1', { input_path: '/x.E01', config: { a: 1 } })
    expect(router.currentRoute.value.name).toBe('esecuzione')
  })
})
