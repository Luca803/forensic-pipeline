import { describe, it, expect, beforeEach, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { Quasar, QOptionGroup, QInput } from 'quasar'
import ApriConfigView from './ApriConfigView.vue'
import FolderBrowser from '../components/FolderBrowser.vue'
import { useCasoStore } from '../stores/caso.js'
import { client } from '../api/client.js'

const FLAG = [
  'extract_document_text', 'extract_app_dbs', 'extract_deleted_sqlite',
  'extract_windows_artifacts', 'extract_emails', 'extract_media_ocr',
  'extract_media_vlm', 'run_carving', 'run_plaso',
]

const STIMA = {
  sec_max: 70, testo_min: '35 s', testo_max: '1 min', dominante: 'media', n_dominante: 100,
}

beforeEach(() => {
  setActivePinia(createPinia())
  vi.restoreAllMocks()
  useCasoStore().corrente = { case_id: 'c1' }
  vi.spyOn(client, 'preview').mockResolvedValue({ counts: { media: 100 }, evidenze: [], stima: STIMA })
  vi.spyOn(client, 'estimate').mockResolvedValue(STIMA)
})

function monta() {
  return mount(ApriConfigView, {
    global: {
      plugins: [[Quasar, {}]],
      stubs: { FolderBrowser: true, QPage: { template: '<div><slot/></div>' } },
    },
  })
}
const scegli = (w, p) => w.findComponent(FolderBrowser).vm.$emit('seleziona', p)
const preset = (w, v) => w.findComponent(QOptionGroup).vm.$emit('update:modelValue', v)

describe('ApriConfigView', () => {
  it('Avvia disabilitato senza input_path', () => {
    const w = monta()
    expect(w.findComponent('[data-testid="avvia"]').props('disable')).toBe(true)
  })

  it('solo struttura: tutti gli estrattori false', async () => {
    const w = monta()
    await scegli(w, '/dati/a.E01')
    await preset(w, 'struttura')
    await w.findComponent('[data-testid="avvia"]').vm.$emit('click')
    const [[p]] = w.emitted('avvia')
    expect(p.input_path).toBe('/dati/a.E01')
    for (const f of FLAG) expect(p.config[f]).toBe(false)
  })

  it('completa: estrattori principali true, pesanti false', async () => {
    const w = monta()
    await scegli(w, '/dati/a.E01')
    await preset(w, 'completa')
    await w.findComponent('[data-testid="avvia"]').vm.$emit('click')
    const [[p]] = w.emitted('avvia')
    for (const f of FLAG.slice(0, 5)) expect(p.config[f]).toBe(true)
    for (const f of FLAG.slice(5)) expect(p.config[f]).toBe(false)
  })

  it('la config emessa include max_workers (selettore thread)', async () => {
    const w = monta()
    await scegli(w, '/dati/a.E01')
    await w.findComponent('[data-testid="avvia"]').vm.$emit('click')
    const [[p]] = w.emitted('avvia')
    expect(p.config.max_workers).toBe(4)
  })

  it('scelta evidenza -> chiama preview e mostra la stima', async () => {
    const w = monta()
    await scegli(w, '/dati/a.E01')
    await flushPromises()
    expect(client.preview).toHaveBeenCalledWith('c1', expect.objectContaining({ input_path: '/dati/a.E01' }))
    const t = w.find('[data-testid="stima"]').text()
    expect(t).toContain('Stima')
    expect(t).toContain('media')
  })

  it('evidenza cifrata -> mostra il campo password', async () => {
    client.preview.mockResolvedValue({
      counts: {}, stima: { sec_max: 0 },
      evidenze: [{ id: '/ev/backup', formato: 'backup iTunes', cifrato: true, errore: 'serve password' }],
    })
    const w = monta()
    await scegli(w, '/ev/backup')
    await flushPromises()
    expect(w.find('[data-testid="password-cifrate"]').exists()).toBe(true)
    expect(w.find('[data-testid="password-input"]').exists()).toBe(true)
  })

  it('password inserita -> inclusa (per ev.id) nella config emessa su Avvia', async () => {
    client.preview.mockResolvedValue({
      counts: {}, stima: { sec_max: 0 },
      evidenze: [{ id: '/ev/backup', formato: 'backup iTunes', cifrato: true, errore: 'serve password' }],
    })
    const w = monta()
    await scegli(w, '/ev/backup')
    await flushPromises()
    await w.findComponent(QInput).vm.$emit('update:modelValue', 'segreta')
    await w.findComponent('[data-testid="avvia"]').vm.$emit('click')
    const [[p]] = w.emitted('avvia')
    expect(p.config.passwords).toEqual({ '/ev/backup': 'segreta' })
  })
})
