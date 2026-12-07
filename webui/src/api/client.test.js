import { describe, it, expect, beforeEach } from 'vitest'
import { api, client } from './client.js'

let ultima
beforeEach(() => {
  sessionStorage.clear()
  ultima = null
  api.defaults.adapter = async (config) => {
    ultima = config
    return { data: {}, status: 200, statusText: 'OK', headers: {}, config }
  }
})

describe('client API', () => {
  it('usa baseURL relativo /api', () => {
    expect(api.defaults.baseURL).toBe('/api')
  })

  it('searchRecords passa i filtri come params', async () => {
    await client.searchRecords('c1', { q: 'gps', solo_cancellati: true })
    expect(ultima.method).toBe('get')
    expect(ultima.url).toBe('/cases/c1/records')
    expect(ultima.params).toEqual({ q: 'gps', solo_cancellati: true })
  })

  it('serializza gli array come parametri ripetuti (tipi=a&tipi=b)', async () => {
    await client.searchRecords('c1', { tipi: ['a', 'b'] })
    const uri = api.getUri(ultima)
    expect(uri).toContain('tipi=a&tipi=b')
  })

  it('aggiunge X-API-Key se presente in sessionStorage', async () => {
    sessionStorage.setItem('tir_tes_api_key', 'segreta')
    await client.health()
    expect(ultima.headers.get('X-API-Key')).toBe('segreta')
  })

  it('non aggiunge header di auth se la chiave manca', async () => {
    await client.health()
    expect(ultima.headers.get('X-API-Key')).toBeFalsy()
  })

  it('createCase invia name/case_id', async () => {
    await client.createCase('Caso', 'c9')
    expect(ultima.method).toBe('post')
    expect(ultima.url).toBe('/cases')
    expect(JSON.parse(ultima.data)).toEqual({ name: 'Caso', case_id: 'c9' })
  })

  it('renameCase invia PATCH con il nuovo nome', async () => {
    await client.renameCase('c1', 'Nuovo')
    expect(ultima.method).toBe('patch')
    expect(ultima.url).toBe('/cases/c1')
    expect(JSON.parse(ultima.data)).toEqual({ name: 'Nuovo' })
  })

  it('deleteCase invia DELETE sul caso', async () => {
    await client.deleteCase('c1')
    expect(ultima.method).toBe('delete')
    expect(ultima.url).toBe('/cases/c1')
  })

  it('startJob invia input_path e config', async () => {
    await client.startJob('c1', { input_path: '/x', config: { a: 1 } })
    expect(ultima.url).toBe('/cases/c1/jobs')
    expect(JSON.parse(ultima.data)).toEqual({ input_path: '/x', config: { a: 1 } })
  })

  it('readArtifact usa responseType blob', async () => {
    await client.readArtifact('c1', 'a/b.png')
    expect(ultima.url).toBe('/cases/c1/artifacts/a/b.png')
    expect(ultima.responseType).toBe('blob')
  })

  it('readArtifact codifica i segmenti del path (spazi/#/%) conservando gli slash', async () => {
    await client.readArtifact('c1', 'foto vacanze/a#1%.png')
    expect(ultima.url).toBe('/cases/c1/artifacts/foto%20vacanze/a%231%25.png')
  })

  it('readEvidenceFile chiama /file con voce_id e responseType blob', async () => {
    await client.readEvidenceFile('c1', '/ev/x.zip:Dump/a.png')
    expect(ultima.method).toBe('get')
    expect(ultima.url).toBe('/cases/c1/file')
    expect(ultima.params).toEqual({ voce_id: '/ev/x.zip:Dump/a.png' })
    expect(ultima.responseType).toBe('blob')
  })

  it('pause/stop/resume e fs mappano gli endpoint', async () => {
    await client.pauseJob('c1', 'j1')
    expect(ultima.url).toBe('/cases/c1/jobs/j1/pause')
    await client.resumeJob('c1', 'j1', { passwords: { e: 'p' } })
    expect(ultima.url).toBe('/cases/c1/jobs/j1/resume')
    expect(JSON.parse(ultima.data)).toEqual({ passwords: { e: 'p' } })
    await client.stopJob('c1', 'j1')
    expect(ultima.url).toBe('/cases/c1/jobs/j1/stop')
    await client.fsEntries('/tmp')
    expect(ultima.url).toBe('/fs/entries')
    expect(ultima.params).toEqual({ path: '/tmp' })
    await client.exportCase('c1', { useful_only: true })
    expect(ultima.url).toBe('/cases/c1/exports')
    await client.getExport('c1', 'e1')
    expect(ultima.url).toBe('/cases/c1/exports/e1')
  })
})
