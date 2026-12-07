import { describe, it, expect, beforeEach, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { Quasar, QLayout, QInput, QToggle, QChip } from 'quasar'
import { h } from 'vue'
import { client } from '../api/client.js'
import { useCasoStore } from '../stores/caso.js'
import { useRisultatiStore } from '../stores/risultati.js'
import FiltriRicerca from './FiltriRicerca.vue'

let sp, store
function monta(record_counts_by_type = { messaggio: 3, chiamata: 1 }) {
  const pinia = createPinia()
  setActivePinia(pinia)
  useCasoStore().corrente = { case_id: 'c1', record_counts_by_type }
  store = useRisultatiStore()
  sp = vi.spyOn(client, 'searchRecords').mockResolvedValue({ total: 0, items: [] })
  return mount({ render: () => h(QLayout, () => h(FiltriRicerca)) }, {
    global: { plugins: [pinia, [Quasar, {}]] },
  })
}
beforeEach(() => vi.restoreAllMocks())

describe('FiltriRicerca', () => {
  it('digitare q aggiorna filtri e cerca', async () => {
    const w = monta()
    w.findComponent(QInput).vm.$emit('update:modelValue', 'ciao')
    await new Promise((r) => setTimeout(r, 0))
    expect(store.filtri.q).toBe('ciao')
    expect(sp).toHaveBeenCalled()
    expect(sp.mock.calls.at(-1)[1]).toMatchObject({ q: 'ciao', offset: 0 })
  })

  it('cliccare un chip categoria imposta tipi', async () => {
    const w = monta()
    const chip = w.findAllComponents(QChip).find((c) => c.text().includes('messaggio'))
    await chip.trigger('click')
    expect(store.filtri.tipi).toEqual(['messaggio'])
    expect(sp.mock.calls.at(-1)[1]).toMatchObject({ tipi: ['messaggio'] })
    await chip.trigger('click')
    expect(store.filtri.tipi).toEqual([])
  })

  it('le chip riflettono i tipi_record realmente presenti nel caso (niente "file")', () => {
    const w = monta({ messaggio: 5, posizione: 2 })
    const testids = w.findAllComponents(QChip).map((c) => c.attributes('data-testid'))
    expect(testids).toContain('chip-messaggio')
    expect(testids).toContain('chip-posizione')
    expect(testids).not.toContain('chip-file') // 'file' non è un tipo_record: niente chip
    expect(testids).not.toContain('chip-chiamata') // non presente nei conteggi del caso
  })

  it('la chip mostra il conteggio del tipo', () => {
    const w = monta({ messaggio: 7 })
    const chip = w.findAllComponents(QChip).find((c) => c.attributes('data-testid') === 'chip-messaggio')
    expect(chip.text()).toContain('7')
  })

  it('il toggle cancellati imposta solo_cancellati', async () => {
    const w = monta()
    const t = w.findAllComponents(QToggle).find((c) => c.attributes('data-testid') === 'solo-cancellati')
    t.vm.$emit('update:modelValue', true)
    await new Promise((r) => setTimeout(r, 0))
    expect(store.filtri.solo_cancellati).toBe(true)
    expect(sp.mock.calls.at(-1)[1]).toMatchObject({ solo_cancellati: true })
  })
})
