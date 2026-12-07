import { describe, it, expect, beforeEach, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createRouter, createMemoryHistory } from 'vue-router'
import { h } from 'vue'
import { Quasar, QLayout, QPageContainer } from 'quasar'
import CasiView from './CasiView.vue'
import { client } from '../api/client.js'

let router, w
async function monta() {
  const pinia = createPinia()
  setActivePinia(pinia)
  router = createRouter({
    history: createMemoryHistory(),
    routes: ['casi', 'apri', 'risultati'].map((name) => ({
      name, path: '/' + name, component: { template: '<i/>' },
    })),
  })
  router.push('/casi')
  await router.isReady()
  const Guscio = { render: () => h(QLayout, null, () => h(QPageContainer, null, () => h(CasiView))) }
  w = mount(Guscio, {
    attachTo: document.body,
    global: { plugins: [[Quasar, {}], pinia, router] },
  })
  await flushPromises()
}

beforeEach(() => {
  vi.restoreAllMocks()
  document.body.innerHTML = ''
  vi.spyOn(client, 'listCases').mockResolvedValue([
    { case_id: 'a', name: 'Caso Alfa', evidence_count: 2 },
    { case_id: 'b', name: 'Caso Beta', evidence_count: 0 },
  ])
})

describe('CasiView', () => {
  it('la tabella mostra i casi', async () => {
    await monta()
    expect(w.text()).toContain('Caso Alfa')
    expect(w.text()).toContain('Caso Beta')
  })

  it('Nuovo caso: conferma chiama createCase e va a ApriConfig', async () => {
    const c = vi.spyOn(client, 'createCase').mockResolvedValue({ case_id: 'n', name: 'N' })
    await monta()
    await w.find('[data-test="nuovo"]').trigger('click')
    await flushPromises()
    const input = document.body.querySelector('input[data-test="nome"]')
    input.value = 'N'
    input.dispatchEvent(new Event('input'))
    await flushPromises()
    document.body.querySelector('[data-test="conferma"]').click()
    await flushPromises()
    expect(c).toHaveBeenCalledWith('N')
    expect(router.currentRoute.value.name).toBe('apri')
  })

  it('«Crea» e\' disabilitato mentre la creazione e\' in volo (no doppio submit)', async () => {
    let risolvi
    vi.spyOn(client, 'createCase').mockReturnValue(new Promise((r) => { risolvi = r }))
    await monta()
    await w.find('[data-test="nuovo"]').trigger('click')
    await flushPromises()
    const input = document.body.querySelector('input[data-test="nome"]')
    input.value = 'N'
    input.dispatchEvent(new Event('input'))
    await flushPromises()
    const btn = document.body.querySelector('[data-test="conferma"]')
    btn.click()
    await flushPromises()
    // create ancora pending -> bottone disabilitato
    expect(btn.getAttribute('aria-disabled')).toBe('true')
    risolvi({ case_id: 'n', name: 'N' })
    await flushPromises()
  })

  it('Elimina: senza conferma non chiama deleteCase; dopo conferma sì', async () => {
    const d = vi.spyOn(client, 'deleteCase').mockResolvedValue()
    await monta()
    // apre il dialog di conferma sulla prima riga (caso 'a')
    await w.findAll('[data-test="elimina"]')[0].trigger('click')
    await flushPromises()
    // la conferma non è ancora stata data -> nessuna chiamata distruttiva
    expect(d).not.toHaveBeenCalled()
    document.body.querySelector('[data-test="conferma-elimina"]').click()
    await flushPromises()
    expect(d).toHaveBeenCalledWith('a')
  })

  it('il clic su Elimina non apre il caso (click.stop)', async () => {
    vi.spyOn(client, 'deleteCase').mockResolvedValue()
    const g = vi.spyOn(client, 'getCase')
    await monta()
    await w.findAll('[data-test="elimina"]')[0].trigger('click')
    await flushPromises()
    expect(g).not.toHaveBeenCalled()
    expect(router.currentRoute.value.name).toBe('casi')
  })

  it('Rinomina: conferma chiama renameCase col nuovo nome', async () => {
    const r = vi.spyOn(client, 'renameCase').mockResolvedValue({ case_id: 'a', name: 'Rinominato' })
    await monta()
    await w.findAll('[data-test="rinomina"]')[0].trigger('click')
    await flushPromises()
    const input = document.body.querySelector('input[data-test="nuovo-nome"]')
    input.value = 'Rinominato'
    input.dispatchEvent(new Event('input'))
    await flushPromises()
    document.body.querySelector('[data-test="conferma-rinomina"]').click()
    await flushPromises()
    expect(r).toHaveBeenCalledWith('a', 'Rinominato')
  })

  it('clic su un caso: apri(id) e va a Risultati', async () => {
    const g = vi.spyOn(client, 'getCase').mockResolvedValue({ case_id: 'a', name: 'Caso Alfa' })
    vi.spyOn(client, 'listEvidence').mockResolvedValue([])
    await monta()
    await w.findAll('tbody tr')[0].trigger('click')
    await flushPromises()
    expect(g).toHaveBeenCalledWith('a')
    expect(router.currentRoute.value.name).toBe('risultati')
  })
})
