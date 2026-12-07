import { describe, it, expect, beforeEach, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { client } from '../api/client.js'
import { useCasoStore } from './caso.js'

beforeEach(() => {
  setActivePinia(createPinia())
  vi.restoreAllMocks()
  try { sessionStorage.clear() } catch { /* no storage */ }
})

describe('store caso', () => {
  it('carica() popola lista dal client', async () => {
    vi.spyOn(client, 'listCases').mockResolvedValue([{ case_id: 'a', name: 'A' }])
    const s = useCasoStore()
    await s.carica()
    expect(s.lista).toEqual([{ case_id: 'a', name: 'A' }])
  })

  it('crea() chiama createCase, imposta corrente e aggiorna la lista', async () => {
    const nuovo = { case_id: 'x', name: 'X', evidence: [] }
    const c = vi.spyOn(client, 'createCase').mockResolvedValue(nuovo)
    vi.spyOn(client, 'listCases').mockResolvedValue([{ case_id: 'x', name: 'X' }])
    const s = useCasoStore()
    const r = await s.crea('X')
    expect(c).toHaveBeenCalledWith('X')
    expect(r).toEqual(nuovo)
    expect(s.corrente).toEqual(nuovo)
    expect(s.lista.map((k) => k.case_id)).toEqual(['x'])
  })

  it('rinomina() chiama renameCase, aggiorna corrente e ricarica la lista', async () => {
    const r = vi.spyOn(client, 'renameCase').mockResolvedValue({ case_id: 'a', name: 'Nuovo' })
    vi.spyOn(client, 'listCases').mockResolvedValue([{ case_id: 'a', name: 'Nuovo' }])
    const s = useCasoStore()
    s.corrente = { case_id: 'a', name: 'Vecchio' }
    await s.rinomina('a', 'Nuovo')
    expect(r).toHaveBeenCalledWith('a', 'Nuovo')
    expect(s.corrente.name).toBe('Nuovo')
    expect(s.lista.map((k) => k.name)).toEqual(['Nuovo'])
  })

  it('rinomina() non tocca corrente se riguarda un altro caso', async () => {
    vi.spyOn(client, 'renameCase').mockResolvedValue({ case_id: 'a', name: 'Nuovo' })
    vi.spyOn(client, 'listCases').mockResolvedValue([])
    const s = useCasoStore()
    s.corrente = { case_id: 'b', name: 'Beta' }
    await s.rinomina('a', 'Nuovo')
    expect(s.corrente.name).toBe('Beta')
  })

  it('elimina() chiama deleteCase, azzera corrente e sessionStorage, poi ricarica', async () => {
    const d = vi.spyOn(client, 'deleteCase').mockResolvedValue()
    vi.spyOn(client, 'listCases').mockResolvedValue([])
    const s = useCasoStore()
    s.corrente = { case_id: 'a', name: 'A' }
    sessionStorage.setItem('tir_tes_case_id', 'a')
    await s.elimina('a')
    expect(d).toHaveBeenCalledWith('a')
    expect(s.corrente).toBeNull()
    expect(sessionStorage.getItem('tir_tes_case_id')).toBeNull()
    expect(s.lista).toEqual([])
  })

  it('elimina() non azzera corrente se riguarda un altro caso', async () => {
    vi.spyOn(client, 'deleteCase').mockResolvedValue()
    vi.spyOn(client, 'listCases').mockResolvedValue([{ case_id: 'b', name: 'B' }])
    const s = useCasoStore()
    s.corrente = { case_id: 'b', name: 'B' }
    await s.elimina('a')
    expect(s.corrente.case_id).toBe('b')
  })

  it('apri() carica caso ed evidenze in corrente', async () => {
    vi.spyOn(client, 'getCase').mockResolvedValue({ case_id: 'a', name: 'A' })
    vi.spyOn(client, 'listEvidence').mockResolvedValue([{ id: 'e1' }])
    const s = useCasoStore()
    await s.apri('a')
    expect(s.corrente).toEqual({ case_id: 'a', name: 'A', evidence: [{ id: 'e1' }] })
  })

  it('crea() salva il case_id in sessionStorage (sopravvive al reload)', async () => {
    vi.spyOn(client, 'createCase').mockResolvedValue({ case_id: 'x', name: 'X', evidence: [] })
    vi.spyOn(client, 'listCases').mockResolvedValue([])
    const s = useCasoStore()
    await s.crea('X')
    expect(sessionStorage.getItem('tir_tes_case_id')).toBe('x')
  })

  it('assicuraCorrente() ritorna il corrente già impostato senza chiamare il client', async () => {
    const g = vi.spyOn(client, 'getCase')
    const s = useCasoStore()
    s.corrente = { case_id: 'a' }
    expect(await s.assicuraCorrente()).toEqual({ case_id: 'a' })
    expect(g).not.toHaveBeenCalled()
  })

  it('assicuraCorrente() ripristina il caso da sessionStorage dopo un reload', async () => {
    sessionStorage.setItem('tir_tes_case_id', 'a')
    vi.spyOn(client, 'getCase').mockResolvedValue({ case_id: 'a', name: 'A' })
    vi.spyOn(client, 'listEvidence').mockResolvedValue([])
    const s = useCasoStore()
    expect(s.corrente).toBeNull()
    const r = await s.assicuraCorrente()
    expect(r.case_id).toBe('a')
    expect(s.corrente.case_id).toBe('a')
  })

  it('assicuraCorrente() ritorna null se non c\'è un id salvato', async () => {
    const s = useCasoStore()
    expect(await s.assicuraCorrente()).toBeNull()
  })

  it('assicuraCorrente() ritorna null (senza lanciare) se il ripristino fallisce', async () => {
    sessionStorage.setItem('tir_tes_case_id', 'a')
    vi.spyOn(client, 'getCase').mockRejectedValue(new Error('boom'))
    vi.spyOn(client, 'listEvidence').mockResolvedValue([])
    const s = useCasoStore()
    expect(await s.assicuraCorrente()).toBeNull()
  })
})
