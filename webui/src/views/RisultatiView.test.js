import { describe, it, expect, beforeEach, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createRouter, createMemoryHistory } from 'vue-router'
import { h } from 'vue'
import { Quasar, QLayout, QPageContainer, Notify } from 'quasar'
import RisultatiView from './RisultatiView.vue'
import AlberoFile from '../components/AlberoFile.vue'
import { useCasoStore } from '../stores/caso.js'
import { useJobStore } from '../stores/job.js'
import { client } from '../api/client.js'

const pagina = (n, da) =>
  Array.from({ length: n }, (_, i) => ({ id: String(da + i), evidenza_id: 'e', percorso: `/f${da + i}`, tipo: 'file' }))

let router
async function monta() {
  router = createRouter({
    history: createMemoryHistory(),
    routes: ['risultati', 'esecuzione'].map((name) => ({ name, path: '/' + name, component: { template: '<i/>' } })),
  })
  router.push('/risultati')
  await router.isReady()
  const Guscio = { render: () => h(QLayout, null, () => h(QPageContainer, null, () => h(RisultatiView))) }
  const w = mount(Guscio, {
    attachTo: document.body,
    global: { plugins: [[Quasar, {}], router], stubs: { FiltriRicerca: true, TabellaRecord: true } },
  })
  await flushPromises()
  return w
}

beforeEach(() => {
  setActivePinia(createPinia())
  vi.restoreAllMocks()
  document.body.innerHTML = ''
  useCasoStore().corrente = { case_id: 'c1' }
  // Default: nessun job interrotto (le prove D2 non hanno crash da riprendere).
  vi.spyOn(useJobStore(), 'jobRiprendibile').mockResolvedValue(null)
})

describe('RisultatiView albero (D2)', () => {
  it('carica i file con limit limitato e "carica altri" avanza offset', async () => {
    const spy = vi.spyOn(client, 'listFiles')
      .mockResolvedValueOnce({ total: 125000, limit: 500, offset: 0, items: pagina(500, 0) })
      .mockResolvedValueOnce({ total: 125000, limit: 500, offset: 500, items: pagina(500, 500) })
    const w = await monta()
    await w.find('[data-testid="toggle-vista"]').trigger('click')
    await flushPromises()
    const p0 = spy.mock.calls[0][1]
    expect(p0.limit).toBeGreaterThan(0)
    expect(p0.limit).toBeLessThanOrEqual(1000)
    expect(p0.offset).toBe(0)
    expect(w.findComponent(AlberoFile).props('files')).toHaveLength(500)
    await w.find('[data-testid="carica-altri"]').trigger('click')
    await flushPromises()
    expect(spy.mock.calls[1][1].offset).toBe(500)
    expect(w.findComponent(AlberoFile).props('files')).toHaveLength(1000)
  })

  it('nasconde "carica altri" quando tutto e\' caricato', async () => {
    vi.spyOn(client, 'listFiles').mockResolvedValue({ total: 3, limit: 500, offset: 0, items: pagina(3, 0) })
    const w = await monta()
    await w.find('[data-testid="toggle-vista"]').trigger('click')
    await flushPromises()
    expect(w.find('[data-testid="carica-altri"]').exists()).toBe(false)
  })

  it('se listFiles fallisce lo notifica invece di bloccarsi in silenzio', async () => {
    const n = vi.spyOn(Notify, 'create').mockImplementation(() => {})
    vi.spyOn(client, 'listFiles').mockRejectedValue(new Error('boom'))
    const w = await monta()
    await w.find('[data-testid="toggle-vista"]').trigger('click')
    await flushPromises()
    expect(n).toHaveBeenCalled()
  })

  it("mostra «mostrati N di M file» quando l'albero e' troncato", async () => {
    vi.spyOn(client, 'listFiles').mockResolvedValue({ total: 125000, limit: 500, offset: 0, items: pagina(500, 0) })
    const w = await monta()
    await w.find('[data-testid="toggle-vista"]').trigger('click')
    await flushPromises()
    const et = w.find('[data-testid="etichetta-troncamento"]')
    expect(et.exists()).toBe(true)
    expect(et.text()).toContain('500')
    expect(et.text()).toContain('125000')
  })

  it('azzera i file dell\'albero quando cambia il caso corrente', async () => {
    vi.spyOn(client, 'listFiles')
      .mockResolvedValueOnce({ total: 125000, limit: 500, offset: 0, items: pagina(500, 0) })
      .mockResolvedValueOnce({ total: 2, limit: 500, offset: 0, items: pagina(2, 0) })
    const w = await monta()
    await w.find('[data-testid="toggle-vista"]').trigger('click')
    await flushPromises()
    expect(w.findComponent(AlberoFile).props('files')).toHaveLength(500)
    // Riapertura di un altro caso: i file del precedente non devono restare.
    useCasoStore().corrente = { case_id: 'c2' }
    await flushPromises()
    expect(w.findComponent(AlberoFile).props('files')).toHaveLength(2)
  })
})

describe('RisultatiView ripresa dopo crash (D1)', () => {
  it('con un job interrotto mostra il banner «Riprendi» e lo riprende verso Esecuzione', async () => {
    const job = useJobStore()
    job.jobRiprendibile.mockResolvedValue({ job_id: 'vecchio', state: 'PAUSED' })
    const r = vi.spyOn(job, 'riprendi').mockResolvedValue({})
    const w = await monta()
    expect(w.find('[data-testid="banner-riprendi"]').exists()).toBe(true)
    const push = vi.spyOn(router, 'push')
    await w.find('[data-testid="riprendi"]').trigger('click')
    await flushPromises()
    expect(r).toHaveBeenCalledWith('c1', 'vecchio')
    expect(push).toHaveBeenCalledWith({ name: 'esecuzione' })
  })

  it('se la ripresa fallisce il banner resta (si puo riprovare) e non si naviga', async () => {
    const job = useJobStore()
    job.jobRiprendibile.mockResolvedValue({ job_id: 'vecchio', state: 'PAUSED' })
    vi.spyOn(job, 'riprendi').mockRejectedValue(new Error('boom'))
    const w = await monta()
    const push = vi.spyOn(router, 'push')
    await w.find('[data-testid="riprendi"]').trigger('click')
    await flushPromises()
    expect(w.find('[data-testid="banner-riprendi"]').exists()).toBe(true)
    expect(push).not.toHaveBeenCalled()
  })

  it('a ripresa riuscita il banner sparisce; un doppio click non lancia due riprese', async () => {
    const job = useJobStore()
    job.jobRiprendibile.mockResolvedValue({ job_id: 'vecchio', state: 'PAUSED' })
    let ok
    const r = vi.spyOn(job, 'riprendi').mockReturnValue(new Promise((res) => { ok = res }))
    const w = await monta()
    const push = vi.spyOn(router, 'push')
    const b = w.find('[data-testid="riprendi"]')
    await b.trigger('click')
    await b.trigger('click')
    expect(r).toHaveBeenCalledTimes(1)
    ok({})
    await flushPromises()
    expect(w.find('[data-testid="banner-riprendi"]').exists()).toBe(false)
    expect(push).toHaveBeenCalledWith({ name: 'esecuzione' })
  })

  it('senza job interrotto non mostra il banner', async () => {
    const w = await monta()
    expect(w.find('[data-testid="banner-riprendi"]').exists()).toBe(false)
  })
})
