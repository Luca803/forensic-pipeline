import { defineStore } from 'pinia'
import { Notify } from 'quasar'
import { client } from '../api/client.js'

// Rende visibile un errore di API (un fallimento silenzioso sembra un freeze) e lo
// rilancia, cosi i chiamanti che decidono in base all'esito (es. navigazione) si fermano.
const notificaErrore = (e, azione) => {
  Notify.create({
    type: 'negative',
    message: `${azione}: ${e?.response?.data?.detail || e?.message || 'errore'}`,
  })
  throw e
}

// Cadenza del polling: 1.5s e un compromesso tra reattivita della UI e carico sul BE.
const INTERVALLO_MS = 1500

// Stati terminali: qui il polling si ferma (il job non cambia piu).
const TERMINALI = new Set(['COMPLETED', 'STOPPED', 'FAILED'])

// Stati "vivi": un job cosi, ritrovato in listJobs, e un'esecuzione interrotta
// (crash/chiusura) da riprendere -> D1.
const RIPRENDIBILI = new Set(['RUNNING', 'PAUSED', 'PAUSING', 'QUEUED', 'STOPPING'])

// Solo stato UI + chiamate al client: nessuna logica di dominio nel FE.
export const useJobStore = defineStore('job', {
  state: () => ({
    corrente: null, // l'ultimo JobStatus noto
    _timer: null, // handle del setTimeout di polling
  }),
  getters: {
    terminale: (s) => !!s.corrente && TERMINALI.has(s.corrente.state),
    inErrore: (s) => s.corrente?.state === 'FAILED',
  },
  actions: {
    // Avvia un nuovo job e comincia a seguirne lo stato.
    async avvia(caseId, payload) {
      try {
        const stato = await client.startJob(caseId, payload)
        this.corrente = stato
        this.poll(caseId, stato.job_id)
        return stato
      } catch (e) {
        notificaErrore(e, 'Avvio estrazione fallito')
      }
    },

    // Interroga il BE in loop finche il job non raggiunge uno stato terminale.
    async poll(caseId, jobId) {
      this.fermaPolling()
      try {
        const stato = await client.getJob(caseId, jobId)
        this.corrente = stato
        if (TERMINALI.has(stato.state)) return // fine: niente nuovo timer
      } catch {
        // Errore transitorio (rete/BE occupato): non perdiamo il job, riproviamo.
      }
      this._timer = setTimeout(() => this.poll(caseId, jobId), INTERVALLO_MS)
    },

    fermaPolling() {
      if (this._timer) {
        clearTimeout(this._timer)
        this._timer = null
      }
    },

    async pausa(caseId, jobId) {
      try {
        this.corrente = await client.pauseJob(caseId, jobId)
        return this.corrente
      } catch (e) {
        notificaErrore(e, 'Pausa fallita')
      }
    },

    async stop(caseId, jobId) {
      try {
        this.corrente = await client.stopJob(caseId, jobId)
        return this.corrente
      } catch (e) {
        notificaErrore(e, 'Stop fallito')
      }
    },

    // v1: la ripresa NON invia nuove password (qui non c'e UI per raccoglierle);
    // riparte dal checkpoint con la configurazione gia salvata nel job.
    async riprendi(caseId, jobId) {
      try {
        const stato = await client.resumeJob(caseId, jobId)
        this.corrente = stato
        this.poll(caseId, stato?.job_id ?? jobId)
        return stato
      } catch (e) {
        notificaErrore(e, 'Ripresa fallita')
      }
    },

    // Cerca tra i job del caso un'esecuzione interrotta da riprendere (D1).
    async jobRiprendibile(caseId) {
      // Best-effort: una sonda fallita degrada a "nessun job interrotto", senza notifiche.
      let jobs
      try {
        jobs = await client.listJobs(caseId)
      } catch {
        return null
      }
      return (jobs || []).find((j) => RIPRENDIBILI.has(j.state)) || null
    },
  },
})
