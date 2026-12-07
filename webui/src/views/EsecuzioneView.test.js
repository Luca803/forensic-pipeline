import { describe, it, expect, beforeEach, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { h } from 'vue'
import { Quasar, QLayout, QPageContainer } from 'quasar'
import { createRouter, createMemoryHistory } from 'vue-router'
import EsecuzioneView from './EsecuzioneView.vue'
import BarraProgresso from '../components/BarraProgresso.vue'
import { useCasoStore } from '../stores/caso.js'
import { useJobStore } from '../stores/job.js'
import { client } from '../api/client.js'

const vuoto = { template: '<div/>' }
const router = createRouter({
  history: createMemoryHistory(),
  routes: [
    { path: '/', name: 'esecuzione', component: vuoto },
    { path: '/risultati', name: 'risultati', component: vuoto },
    { path: '/riepilogo', name: 'riepilogo', component: vuoto },
  ],
})

let w, job
function monta() {
  const Guscio = { render: () => h(QLayout, null, () => h(QPageContainer, null, () => h(EsecuzioneView))) }
  w = mount(Guscio, {
    attachTo: document.body,
    global: { plugins: [[Quasar, {}], router], stubs: { AlberoFile: true } },
  })
  return flushPromises()
}

beforeEach(() => {
  setActivePinia(createPinia())
  vi.restoreAllMocks()
  document.body.innerHTML = ''
  vi.spyOn(client, 'listFiles').mockResolvedValue({ items: [] })
  useCasoStore().corrente = { case_id: 'c1' }
  job = useJobStore()
})

describe('EsecuzioneView', () => {
  it('la barra riflette processed/total', async () => {
    job.corrente = { job_id: 'j', state: 'RUNNING', phase: 'EXTRACTION', processed_items: 4, total_items: 10 }
    await monta()
    expect(w.findComponent(BarraProgresso).props('value')).toBeCloseTo(0.4)
  })

  it('Pausa/Stop chiamano le azioni dello store', async () => {
    job.corrente = { job_id: 'j', state: 'RUNNING', phase: 'EXTRACTION', processed_items: 1, total_items: 10 }
    const p = vi.spyOn(job, 'pausa').mockResolvedValue({})
    const st = vi.spyOn(job, 'stop').mockResolvedValue({})
    await monta()
    await w.find('[data-testid="pausa"]').trigger('click')
    await w.find('[data-testid="stop"]').trigger('click')
    expect(p).toHaveBeenCalledWith('c1', 'j')
    expect(st).toHaveBeenCalledWith('c1', 'j')
  })

  it('mostra il banner «Riprendi» quando esiste un job interrotto e lo riprende (D1)', async () => {
    vi.spyOn(job, 'jobRiprendibile').mockResolvedValue({ job_id: 'vecchio', state: 'PAUSED' })
    const r = vi.spyOn(job, 'riprendi').mockResolvedValue({})
    await monta()
    expect(w.find('[data-testid="banner-riprendi"]').exists()).toBe(true)
    await w.find('[data-testid="riprendi"]').trigger('click')
    await flushPromises()
    expect(r).toHaveBeenCalledWith('c1', 'vecchio')
  })

  it("mostra «primi 1000 di N» quando l'inventario supera 1000 voci", async () => {
    vi.spyOn(client, 'listFiles').mockResolvedValue({
      total: 5000,
      limit: 1000,
      offset: 0,
      items: Array.from({ length: 1000 }, (_, i) => ({ id: String(i), evidenza_id: 'e', percorso: `/f${i}`, tipo: 'file' })),
    })
    job.corrente = { job_id: 'j', state: 'RUNNING', phase: 'INVENTORY', processed_items: 1000, total_items: 5000 }
    await monta()
    const et = w.find('[data-testid="etichetta-troncamento"]')
    expect(et.exists()).toBe(true)
    expect(et.text()).toContain('1000')
    expect(et.text()).toContain('5000')
  })

  it('mostra lo spinner mentre il job è attivo (RUNNING)', async () => {
    job.corrente = { job_id: 'j', state: 'RUNNING', phase: 'EXTRACTION', processed_items: 1, total_items: 10 }
    await monta()
    expect(w.find('[data-testid="spinner-attivo"]').exists()).toBe(true)
    expect(w.find('[data-testid="vedi-risultati"]').exists()).toBe(false)
  })

  it('a job COMPLETED: niente spinner, compare «Vedi risultati» che naviga a risultati', async () => {
    const push = vi.spyOn(router, 'push')
    job.corrente = { job_id: 'j', state: 'COMPLETED', phase: 'DONE', processed_items: 10, total_items: 10 }
    await monta()
    expect(w.find('[data-testid="spinner-attivo"]').exists()).toBe(false)
    const btn = w.find('[data-testid="vedi-risultati"]')
    expect(btn.exists()).toBe(true)
    await btn.trigger('click')
    expect(push).toHaveBeenCalledWith({ name: 'risultati' })
  })

  it('alla transizione a COMPLETED: aggiorna il caso e va in automatico al Riepilogo', async () => {
    const apri = vi.spyOn(useCasoStore(), 'apri').mockResolvedValue({})
    const push = vi.spyOn(router, 'push')
    job.corrente = { job_id: 'j', state: 'RUNNING', phase: 'EXTRACTION', processed_items: 8, total_items: 8 }
    await monta()
    expect(push).not.toHaveBeenCalledWith({ name: 'riepilogo' })   // ancora in corso
    job.corrente = { ...job.corrente, state: 'COMPLETED', phase: 'DONE' }  // transizione
    await flushPromises()
    expect(apri).toHaveBeenCalledWith('c1')
    expect(push).toHaveBeenCalledWith({ name: 'riepilogo' })
  })

  it('stato FAILED mostra last_error (errore non silenzioso)', async () => {
    job.corrente = {
      job_id: 'j',
      state: 'FAILED',
      phase: 'EXTRACTION',
      processed_items: 1,
      total_items: 5,
      last_error: 'BitLocker: chiave errata',
    }
    await monta()
    expect(w.find('[data-testid="errore"]').exists()).toBe(true)
    expect(w.text()).toContain('BitLocker: chiave errata')
  })
})
