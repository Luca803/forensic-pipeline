import { describe, it, expect, beforeEach, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { Quasar, QLayout } from 'quasar'
import { h } from 'vue'
import { client } from '../api/client.js'
import { useCasoStore } from '../stores/caso.js'
import DettaglioRecord from './DettaglioRecord.vue'
import AnteprimaMedia from './AnteprimaMedia.vue'
import TabellaRecord from './TabellaRecord.vue'

function monta(comp, props) {
  const pinia = createPinia()
  setActivePinia(pinia)
  useCasoStore().corrente = { case_id: 'c1' }
  return { pinia, w: mount({ render: () => h(QLayout, () => h(comp, props)) }, {
    attachTo: document.body, global: { plugins: [pinia, [Quasar, {}]] },
  }) }
}

beforeEach(() => {
  vi.restoreAllMocks()
  document.body.innerHTML = ''
  URL.createObjectURL = vi.fn(() => 'blob:x')
  URL.revokeObjectURL = vi.fn()
})

describe('DettaglioRecord', () => {
  it('mostra i campi di dati', async () => {
    monta(DettaglioRecord, { record: { id: 'r', tipo_record: 'messaggio', dati: { app: 'WhatsApp', testo: 'ciao' } } })
    await flushPromises()
    const t = document.body.textContent
    expect(t).toContain('app')
    expect(t).toContain('WhatsApp')
    expect(t).toContain('ciao')
  })

  it('con dati.media chiede readArtifact e mostra l\'anteprima', async () => {
    const sp = vi.spyOn(client, 'readArtifact').mockResolvedValue(new Blob(['x'], { type: 'image/png' }))
    monta(DettaglioRecord, { record: { id: 'r', dati: { media: 'e1/img/a.png' } } })
    await flushPromises()
    expect(sp).toHaveBeenCalledWith('c1', 'e1/img/a.png')
    expect(document.querySelector('[data-testid="anteprima-img"]')).not.toBeNull()
  })

  it('senza media non chiama readArtifact', async () => {
    const sp = vi.spyOn(client, 'readArtifact')
    monta(DettaglioRecord, { record: { id: 'r', dati: { testo: 't' } } })
    await flushPromises()
    expect(sp).not.toHaveBeenCalled()
  })

  it('con voce_id e dati.mime immagine legge i byte dall\'evidenza e mostra l\'anteprima', async () => {
    const sp = vi.spyOn(client, 'readEvidenceFile').mockResolvedValue(new Blob(['x'], { type: 'image/png' }))
    monta(DettaglioRecord, { record: { id: 'r', voce_id: '/ev/x.zip:a.png', dati: { mime: 'image/png' } } })
    await flushPromises()
    expect(sp).toHaveBeenCalledWith('c1', '/ev/x.zip:a.png')
    expect(document.querySelector('[data-testid="anteprima-byte"]')).not.toBeNull()
    expect(document.querySelector('[data-testid="anteprima-img"]')).not.toBeNull()
  })

  it('click su una riga della tabella emette apri col record', async () => {
    vi.spyOn(client, 'searchRecords').mockResolvedValue({
      total: 1, items: [{ id: 'a', tipo_record: 'messaggio', estrattore: 'x', dati: { testo: 'z' } }],
    })
    const { w } = monta(TabellaRecord, {})
    await flushPromises()
    await w.find('[data-testid="riga"]').trigger('click')
    expect(w.findComponent(TabellaRecord).emitted('apri')[0][0].id).toBe('a')
  })
})

describe('AnteprimaMedia', () => {
  it('PDF in iframe e revoca dell\'object URL allo smontaggio', async () => {
    vi.spyOn(client, 'readArtifact').mockResolvedValue(new Blob(['x'], { type: 'application/pdf' }))
    const w = mount(AnteprimaMedia, { props: { caseId: 'c1', path: 'a.pdf' }, global: { plugins: [[Quasar, {}]] } })
    await flushPromises()
    expect(w.find('iframe').attributes('src')).toBe('blob:x')
    w.unmount()
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:x')
  })

  it('errore di caricamento mostrato inline', async () => {
    vi.spyOn(client, 'readArtifact').mockRejectedValue(new Error('404'))
    const w = mount(AnteprimaMedia, { props: { caseId: 'c1', path: 'a.png' }, global: { plugins: [[Quasar, {}]] } })
    await flushPromises()
    expect(w.find('[data-testid="anteprima-errore"]').text()).toContain('404')
  })
})
