import { describe, it, expect, beforeEach, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { h } from 'vue'
import { Quasar, QLayout, QPageContainer, Notify } from 'quasar'
import RiepilogoView from './RiepilogoView.vue'
import { useCasoStore } from '../stores/caso.js'
import { client } from '../api/client.js'

async function monta() {
  const Guscio = { render: () => h(QLayout, null, () => h(QPageContainer, null, () => h(RiepilogoView))) }
  const w = mount(Guscio, { attachTo: document.body, global: { plugins: [[Quasar, {}]] } })
  await flushPromises()
  await flushPromises()
  return w
}

const CASO_2EV = {
  case_id: 'c1',
  evidence: [
    {
      id: 'E1', percorso: '/img/iphone.tar', formato: 'FFS', strato: 'mobile', adattatore: 'archivio',
      cifrato: false, meta: { modello: 'iPhone 11', os: 'iOS 16' },
      record_count: 120, record_counts_by_type: { messaggio: 80, posizione: 40 },
      deleted_count: 7, apps: ['WhatsApp', 'Telegram'], date_min: '2024-01-15', date_max: '2024-01-23',
    },
    {
      id: 'E2', percorso: '/img/pixel.zip', formato: 'FFS', strato: 'mobile', adattatore: 'archivio',
      cifrato: true, meta: {}, record_count: 5, record_counts_by_type: { nota: 5 },
      deleted_count: 0, apps: [], date_min: null, date_max: null,
    },
  ],
}

beforeEach(() => {
  setActivePinia(createPinia())
  vi.restoreAllMocks()
  document.body.innerHTML = ''
  useCasoStore().corrente = { case_id: 'c1' }
})

describe('RiepilogoView (F12 cruscotto per-evidenza)', () => {
  it('una scheda per evidenza con device, conteggi, cancellati, tipi e date', async () => {
    vi.spyOn(client, 'getCase').mockResolvedValue(CASO_2EV)
    const w = await monta()
    const cards = w.findAll('[data-testid="evidenza-card"]')
    expect(cards).toHaveLength(2)

    const c0 = cards[0]
    expect(c0.find('[data-testid="evidenza-nome"]').text()).toContain('iPhone 11')   // dal meta
    expect(c0.find('[data-testid="evidenza-record"]').text()).toContain('120')
    expect(c0.find('[data-testid="evidenza-cancellati"]').text()).toContain('7')
    expect(c0.find('[data-testid="evidenza-tipi"]').text()).toContain('messaggio: 80')
    expect(c0.find('[data-testid="evidenza-date"]').text()).toContain('2024-01-15')
    expect(c0.find('[data-testid="evidenza-app"]').text()).toContain('WhatsApp')

    const c1 = cards[1]
    expect(c1.find('[data-testid="evidenza-cifrato"]').exists()).toBe(true)           // cifrata
    expect(c1.find('[data-testid="evidenza-cancellati"]').exists()).toBe(false)       // 0 -> niente chip
    expect(c1.find('[data-testid="evidenza-date"]').exists()).toBe(false)             // date assenti

    expect(w.find('[data-testid="riepilogo-totali"]').text()).toContain('2 evidenze')
    expect(w.find('[data-testid="riepilogo-totali"]').text()).toContain('125 record') // 120 + 5
  })

  it('stato vuoto quando il caso non ha evidenze', async () => {
    vi.spyOn(client, 'getCase').mockResolvedValue({ case_id: 'c1', evidence: [] })
    const w = await monta()
    expect(w.find('[data-testid="riepilogo-vuoto"]').exists()).toBe(true)
    expect(w.findAll('[data-testid="evidenza-card"]')).toHaveLength(0)
  })

  it('se get_case fallisce lo notifica e non resta in caricamento', async () => {
    const n = vi.spyOn(Notify, 'create').mockImplementation(() => {})
    vi.spyOn(client, 'getCase').mockRejectedValue(new Error('boom'))
    const w = await monta()
    expect(n).toHaveBeenCalled()
    expect(w.find('[data-testid="riepilogo-caricamento"]').exists()).toBe(false)
  })
})
