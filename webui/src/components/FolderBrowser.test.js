import { describe, it, expect, beforeEach, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { Quasar } from 'quasar'
import FolderBrowser from './FolderBrowser.vue'
import { client } from '../api/client.js'

async function monta() {
  const w = mount(FolderBrowser, { global: { plugins: [[Quasar, {}]] } })
  await flushPromises()
  return w
}
const voci = (w) => w.findAll('[data-testid="nome"]').map((v) => v.text())

beforeEach(() => {
  vi.restoreAllMocks()
  vi.spyOn(client, 'fsRoots').mockResolvedValue([{ path: '/dati', name: 'dati' }])
})

describe('FolderBrowser', () => {
  it('mostra le radici', async () => {
    const w = await monta()
    expect(voci(w)).toEqual(['dati'])
  })

  it('click su cartella chiama fsEntries e rende le voci', async () => {
    const e = vi.spyOn(client, 'fsEntries').mockResolvedValue([
      { name: 'sub', path: '/dati/sub', is_dir: true, size: 0 },
      { name: 'a.E01', path: '/dati/a.E01', is_dir: false, size: 5 },
    ])
    const w = await monta()
    await w.find('[data-testid="voce"]').trigger('click')
    await flushPromises()
    expect(e).toHaveBeenCalledWith('/dati')
    expect(voci(w)).toEqual(['sub', 'a.E01'])
  })

  it('click su file emette seleziona col percorso', async () => {
    vi.spyOn(client, 'fsEntries').mockResolvedValue([
      { name: 'a.E01', path: '/dati/a.E01', is_dir: false, size: 5 },
    ])
    const w = await monta()
    await w.find('[data-testid="voce"]').trigger('click')
    await flushPromises()
    await w.find('[data-testid="voce"]').trigger('click')
    expect(w.emitted('seleziona')[0]).toEqual(['/dati/a.E01'])
  })

  it('il pulsante "Seleziona" sceglie una cartella SENZA entrarci', async () => {
    const e = vi.spyOn(client, 'fsEntries').mockResolvedValue([
      { name: 'sub', path: '/dati/sub', is_dir: true, size: null },
      { name: 'a.E01', path: '/dati/a.E01', is_dir: false, size: 5 },
    ])
    const w = await monta()
    await w.find('[data-testid="voce"]').trigger('click') // entra in /dati
    await flushPromises()
    e.mockClear()
    await w.findAll('[data-testid="seleziona"]')[0].trigger('click') // riga 'sub' (cartella)
    expect(w.emitted('seleziona').at(-1)).toEqual(['/dati/sub'])
    expect(e).not.toHaveBeenCalled() // non ha navigato dentro la cartella
  })

  it('evidenzia la voce selezionata (prop selezionato)', async () => {
    vi.spyOn(client, 'fsEntries').mockResolvedValue([
      { name: 'sub', path: '/dati/sub', is_dir: true, size: null },
    ])
    const w = mount(FolderBrowser, {
      props: { selezionato: '/dati/sub' },
      global: { plugins: [[Quasar, {}]] },
    })
    await flushPromises()
    await w.find('[data-testid="voce"]').trigger('click') // entra in /dati -> mostra 'sub'
    await flushPromises()
    expect(w.find('.q-item--active').exists()).toBe(true)
  })

  it('mostra errori del client inline', async () => {
    vi.spyOn(client, 'fsEntries').mockRejectedValue({ response: { data: { detail: 'Fuori radice' } } })
    const w = await monta()
    await w.find('[data-testid="voce"]').trigger('click')
    await flushPromises()
    expect(w.find('[data-testid="errore"]').text()).toContain('Fuori radice')
  })

  it('"Radici" riporta alla lista delle radici', async () => {
    vi.spyOn(client, 'fsEntries').mockResolvedValue([])
    const w = await monta()
    await w.find('[data-testid="voce"]').trigger('click')
    await flushPromises()
    await w.find('[data-testid="radici"]').trigger('click')
    await flushPromises()
    expect(voci(w)).toEqual(['dati'])
  })

  it('"Su di un livello" carica la cartella padre del path corrente', async () => {
    vi.spyOn(client, 'fsEntries').mockImplementation((p) => {
      if (p === '/dati') return Promise.resolve([{ name: 'sub', path: '/dati/sub', is_dir: true, size: null }])
      if (p === '/dati/sub') return Promise.resolve([{ name: 'a.txt', path: '/dati/sub/a.txt', is_dir: false, size: 10 }])
      return Promise.resolve([])
    })
    const w = await monta()
    // Entra nella radice /dati: "Su" resta nascosto perche' /dati e' una radice consentita.
    await w.find('[data-testid="voce"]').trigger('click')
    await flushPromises()
    expect(w.find('[data-testid="su"]').exists()).toBe(false)
    // Scende in /dati/sub: ora "Su" compare.
    await w.find('[data-testid="voce"]').trigger('click')
    await flushPromises()
    const su = w.find('[data-testid="su"]')
    expect(su.exists()).toBe(true)
    await su.trigger('click')
    await flushPromises()
    expect(client.fsEntries).toHaveBeenLastCalledWith('/dati')
    expect(voci(w)).toEqual(['sub'])
  })

  it('se fsRoots fallisce al mount mostra il banner di errore', async () => {
    client.fsRoots.mockRejectedValue({ response: { data: { detail: 'Radici non disponibili' } } })
    const w = await monta()
    expect(w.find('[data-testid="errore"]').exists()).toBe(true)
    expect(w.find('[data-testid="errore"]').text()).toContain('Radici non disponibili')
  })
})
