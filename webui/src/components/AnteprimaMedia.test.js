import { describe, it, expect, beforeEach, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { Quasar, QImg } from 'quasar'
import AnteprimaMedia from './AnteprimaMedia.vue'
import { client } from '../api/client.js'

// jsdom non implementa createObjectURL/revokeObjectURL: li simuliamo.
beforeEach(() => {
  vi.restoreAllMocks()
  globalThis.URL.createObjectURL = vi.fn(() => 'blob:finto')
  globalThis.URL.revokeObjectURL = vi.fn()
})

async function monta(path, type = 'application/octet-stream') {
  vi.spyOn(client, 'readArtifact').mockResolvedValue(new Blob([new Uint8Array([1, 2, 3])], { type }))
  const w = mount(AnteprimaMedia, {
    props: { caseId: 'c1', path },
    global: { plugins: [[Quasar, {}]] },
  })
  await flushPromises()
  return w
}

describe('AnteprimaMedia', () => {
  it('un path audio produce un elemento <audio>', async () => {
    const w = await monta('/dati/registrazione.mp3', 'audio/mpeg')
    expect(w.find('audio').exists()).toBe(true)
    expect(w.find('video').exists()).toBe(false)
  })

  it('un path video produce un elemento <video>', async () => {
    const w = await monta('/dati/clip.mp4', 'video/mp4')
    expect(w.find('video').exists()).toBe(true)
    expect(w.find('audio').exists()).toBe(false)
  })

  it('su errore di caricamento immagine mostra il fallback testuale', async () => {
    const w = await monta('/dati/foto.jpg', 'image/jpeg')
    expect(w.findComponent(QImg).exists()).toBe(true)
    await w.findComponent(QImg).vm.$emit('error')
    await flushPromises()
    expect(w.text()).toContain('Anteprima non disponibile')
  })

  it('in modalita voceId legge i byte dall\'evidenza e deduce il tipo dal mime', async () => {
    const sp = vi.spyOn(client, 'readEvidenceFile')
      .mockResolvedValue(new Blob([new Uint8Array([1, 2, 3])], { type: 'application/octet-stream' }))
    const w = mount(AnteprimaMedia, {
      props: { caseId: 'c1', voceId: '/ev/x.zip:Dump/a.png', mime: 'image/png' },
      global: { plugins: [[Quasar, {}]] },
    })
    await flushPromises()
    expect(sp).toHaveBeenCalledWith('c1', '/ev/x.zip:Dump/a.png')
    expect(w.findComponent(QImg).exists()).toBe(true)
  })
})
