import { describe, it, expect, beforeEach, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { Notify } from 'quasar'
import { client } from '../api/client.js'
import { useCasoStore } from './caso.js'
import { useRisultatiStore } from './risultati.js'

let s
beforeEach(() => {
  setActivePinia(createPinia())
  vi.restoreAllMocks()
  useCasoStore().corrente = { case_id: 'c1' }
  s = useRisultatiStore()
})

describe('store risultati', () => {
  it('cerca() legge total e items dalla busta SearchResult', async () => {
    const sp = vi.spyOn(client, 'searchRecords').mockResolvedValue({
      case_id: 'c1', total: 42, limit: 25, offset: 0, items: [{ id: 'r1' }],
    })
    await s.cerca()
    expect(sp.mock.calls[0][0]).toBe('c1')
    expect(s.righe).toEqual([{ id: 'r1' }])
    expect(s.totale).toBe(42)
  })

  it('passa i filtri impostati (solo_cancellati, app, tipi) alla chiamata', async () => {
    const sp = vi.spyOn(client, 'searchRecords').mockResolvedValue({ total: 0, items: [] })
    s.filtri.solo_cancellati = true
    s.filtri.app = 'WhatsApp'
    s.filtri.tipi = ['messaggio']
    await s.cerca()
    expect(sp.mock.calls[0][1]).toMatchObject({
      solo_cancellati: true, app: 'WhatsApp', tipi: ['messaggio'],
    })
  })

  it('omette i filtri vuoti', async () => {
    const sp = vi.spyOn(client, 'searchRecords').mockResolvedValue({ total: 0, items: [] })
    await s.cerca()
    const p = sp.mock.calls[0][1]
    expect(p).not.toHaveProperty('q')
    expect(p).not.toHaveProperty('tipi')
    expect(p).not.toHaveProperty('solo_cancellati')
    expect(p).toMatchObject({ limit: 25, offset: 0 })
  })

  it('pagina() passa limit e offset', async () => {
    const sp = vi.spyOn(client, 'searchRecords').mockResolvedValue({ total: 100, items: [] })
    await s.pagina(3, 50)
    expect(sp.mock.calls[0][1]).toMatchObject({ limit: 50, offset: 100 })
  })

  it('cambiaFiltro() azzera offset e ricerca', async () => {
    const sp = vi.spyOn(client, 'searchRecords').mockResolvedValue({ total: 0, items: [] })
    s.filtri.offset = 75
    await s.cambiaFiltro({ q: 'ciao' })
    expect(sp.mock.calls[0][1]).toMatchObject({ q: 'ciao', offset: 0 })
  })

  it('esporta() chiama exportCase e espone export_id/sha256', async () => {
    const sp = vi.spyOn(client, 'exportCase').mockResolvedValue({
      case_id: 'c1', export_id: 'x1', export_dir: '/d', manifest: {}, sha256: { 'albero.md': 'abc' },
    })
    await s.esporta({ solo_utili: true })
    expect(sp).toHaveBeenCalledWith('c1', { solo_utili: true })
    expect(s.esportazione.export_id).toBe('x1')
    expect(s.esportazione.sha256['albero.md']).toBe('abc')
  })

  it('cerca() notifica l\'errore invece di fallire in silenzio', async () => {
    const n = vi.spyOn(Notify, 'create').mockImplementation(() => {})
    vi.spyOn(client, 'searchRecords').mockRejectedValue(new Error('boom'))
    await expect(s.cerca()).rejects.toThrow()
    expect(n).toHaveBeenCalled()
    expect(s.caricamento).toBe(false) // il finally ripristina lo stato (niente freeze)
  })

  it('esporta() notifica l\'errore invece di fallire in silenzio', async () => {
    const n = vi.spyOn(Notify, 'create').mockImplementation(() => {})
    vi.spyOn(client, 'exportCase').mockRejectedValue(new Error('boom'))
    await expect(s.esporta({})).rejects.toThrow()
    expect(n).toHaveBeenCalled()
  })

  it('scaricaFileExport() notifica l\'errore invece di fallire in silenzio', async () => {
    s.esportazione = { export_id: 'x1', sha256: {} }
    const n = vi.spyOn(Notify, 'create').mockImplementation(() => {})
    vi.spyOn(client, 'readExportFile').mockRejectedValue(new Error('boom'))
    await expect(s.scaricaFileExport('albero.md')).rejects.toThrow()
    expect(n).toHaveBeenCalled()
  })

  it('scaricaFileExport passa dal client (blob), non da un href nudo', async () => {
    s.esportazione = { export_id: 'x1', sha256: {} }
    const sp = vi.spyOn(client, 'readExportFile').mockResolvedValue(new Blob(['a']))
    URL.createObjectURL = vi.fn(() => 'blob:y')
    URL.revokeObjectURL = vi.fn()
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    await s.scaricaFileExport('albero.md')
    expect(sp).toHaveBeenCalledWith('c1', 'x1', 'albero.md')
    expect(click).toHaveBeenCalled()
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:y')
  })
})
