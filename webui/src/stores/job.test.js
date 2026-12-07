import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { Notify } from 'quasar'
import { client } from '../api/client.js'
import { useJobStore } from './job.js'

beforeEach(() => {
  setActivePinia(createPinia())
  vi.restoreAllMocks()
})
afterEach(() => {
  vi.useRealTimers()
})

describe('store job', () => {
  it('avvia() chiama startJob, salva job_id e avvia il polling', async () => {
    vi.useFakeTimers()
    const s0 = { job_id: 'j1', state: 'QUEUED', phase: 'DISCOVERY', processed_items: 0, total_items: 0 }
    const st = vi.spyOn(client, 'startJob').mockResolvedValue(s0)
    vi.spyOn(client, 'getJob').mockResolvedValue({ ...s0, state: 'COMPLETED', phase: 'DONE' })
    const s = useJobStore()
    await s.avvia('c1', { input_path: '/x.E01', config: {} })
    expect(st).toHaveBeenCalledWith('c1', { input_path: '/x.E01', config: {} })
    expect(s.corrente.job_id).toBe('j1')
  })

  it('poll() aggiorna state/phase/progresso e si ferma su COMPLETED', async () => {
    vi.useFakeTimers()
    const g = vi
      .spyOn(client, 'getJob')
      .mockResolvedValueOnce({ job_id: 'j', state: 'RUNNING', phase: 'INVENTORY', processed_items: 3, total_items: 10 })
      .mockResolvedValueOnce({ job_id: 'j', state: 'RUNNING', phase: 'EXTRACTION', processed_items: 7, total_items: 10 })
      .mockResolvedValueOnce({ job_id: 'j', state: 'COMPLETED', phase: 'DONE', processed_items: 10, total_items: 10 })
    const s = useJobStore()
    await s.poll('c', 'j')
    expect(s.corrente.state).toBe('RUNNING')
    expect(s.corrente.phase).toBe('INVENTORY')
    expect(s.corrente.processed_items).toBe(3)
    await vi.advanceTimersByTimeAsync(1600)
    expect(s.corrente.phase).toBe('EXTRACTION')
    await vi.advanceTimersByTimeAsync(1600)
    expect(s.corrente.state).toBe('COMPLETED')
    // Stato terminale: il polling non chiama piu getJob.
    await vi.advanceTimersByTimeAsync(5000)
    expect(g).toHaveBeenCalledTimes(3)
  })

  it('poll() si ferma su STOPPED', async () => {
    vi.useFakeTimers()
    const g = vi
      .spyOn(client, 'getJob')
      .mockResolvedValue({ job_id: 'j', state: 'STOPPED', phase: 'DONE', processed_items: 1, total_items: 2 })
    const s = useJobStore()
    await s.poll('c', 'j')
    await vi.advanceTimersByTimeAsync(5000)
    expect(g).toHaveBeenCalledTimes(1)
    expect(s.corrente.state).toBe('STOPPED')
  })

  it('un job FAILED espone last_error (errore non silenzioso)', async () => {
    vi.useFakeTimers()
    vi.spyOn(client, 'getJob').mockResolvedValue({
      job_id: 'j',
      state: 'FAILED',
      phase: 'EXTRACTION',
      processed_items: 1,
      total_items: 5,
      last_error: 'BitLocker: chiave errata',
    })
    const s = useJobStore()
    await s.poll('c', 'j')
    expect(s.corrente.state).toBe('FAILED')
    expect(s.corrente.last_error).toBe('BitLocker: chiave errata')
  })

  it('jobRiprendibile() ritorna il job interrotto (RUNNING/PAUSED)', async () => {
    vi.spyOn(client, 'listJobs').mockResolvedValue([
      { job_id: 'vecchio', state: 'COMPLETED' },
      { job_id: 'vivo', state: 'PAUSED' },
    ])
    const s = useJobStore()
    const j = await s.jobRiprendibile('c')
    expect(j.job_id).toBe('vivo')
  })

  it('jobRiprendibile() ritorna null se tutti i job sono terminali', async () => {
    vi.spyOn(client, 'listJobs').mockResolvedValue([
      { job_id: 'a', state: 'COMPLETED' },
      { job_id: 'b', state: 'STOPPED' },
      { job_id: 'c', state: 'FAILED' },
    ])
    const s = useJobStore()
    expect(await s.jobRiprendibile('c')).toBe(null)
  })

  it('jobRiprendibile() ritorna null (non lancia) se listJobs fallisce', async () => {
    vi.spyOn(client, 'listJobs').mockRejectedValue(new Error('503'))
    const s = useJobStore()
    expect(await s.jobRiprendibile('c')).toBe(null)
  })

  it('pausa/stop inoltrano al client', async () => {
    const p = vi.spyOn(client, 'pauseJob').mockResolvedValue({ job_id: 'j', state: 'PAUSING' })
    const st = vi.spyOn(client, 'stopJob').mockResolvedValue({ job_id: 'j', state: 'STOPPING' })
    const s = useJobStore()
    await s.pausa('c', 'j')
    await s.stop('c', 'j')
    expect(p).toHaveBeenCalledWith('c', 'j')
    expect(st).toHaveBeenCalledWith('c', 'j')
  })

  it('pausa() notifica l\'errore invece di fallire in silenzio', async () => {
    const n = vi.spyOn(Notify, 'create').mockImplementation(() => {})
    vi.spyOn(client, 'pauseJob').mockRejectedValue(new Error('boom'))
    const s = useJobStore()
    await expect(s.pausa('c', 'j')).rejects.toThrow()
    expect(n).toHaveBeenCalled()
  })

  it('avvia() notifica l\'errore e lo rilancia (per fermare la navigazione)', async () => {
    const n = vi.spyOn(Notify, 'create').mockImplementation(() => {})
    vi.spyOn(client, 'startJob').mockRejectedValue(new Error('boom'))
    const s = useJobStore()
    await expect(s.avvia('c', { input_path: '/x', config: {} })).rejects.toThrow()
    expect(n).toHaveBeenCalled()
    expect(s.corrente).toBe(null) // nessun job spurio salvato
  })

  it('riprendi() chiama resumeJob e riavvia il polling (v1: senza nuove password)', async () => {
    vi.useFakeTimers()
    const r = vi
      .spyOn(client, 'resumeJob')
      .mockResolvedValue({ job_id: 'j', state: 'RUNNING', phase: 'EXTRACTION', processed_items: 5, total_items: 10 })
    // getJob risponde ancora RUNNING: la ripresa riaccende il polling.
    const g = vi
      .spyOn(client, 'getJob')
      .mockResolvedValue({ job_id: 'j', state: 'RUNNING', phase: 'EXTRACTION', processed_items: 6, total_items: 10 })
    const s = useJobStore()
    await s.riprendi('c', 'j')
    await vi.advanceTimersByTimeAsync(0) // lascia girare la prima tornata di polling
    expect(r).toHaveBeenCalledWith('c', 'j')
    expect(g).toHaveBeenCalledWith('c', 'j')
    expect(s.corrente.state).toBe('RUNNING')
    s.fermaPolling()
  })
})
