import { defineStore } from 'pinia'
import { Notify } from 'quasar'
import { client } from '../api/client.js'
import { useCasoStore } from './caso.js'

// Rende visibile un errore di API (altrimenti un fallimento silenzioso sembra un freeze)
// e lo rilancia, cosi i chiamanti che decidono in base all'esito si fermano.
const notificaErrore = (e, azione) => {
  Notify.create({
    type: 'negative',
    message: `${azione}: ${e?.response?.data?.detail || e?.message || 'errore'}`,
  })
  throw e
}

const vuoti = () => ({
  q: '', tipi: [], estrattore: '', app: '', interlocutore: '',
  data_da: '', data_a: '', direzione: null,
  con_allegati_media: false, solo_cancellati: false,
  limit: 25, offset: 0,
})

// Solo stato UI: traduce i filtri in parametri e tiene i risultati.
export const useRisultatiStore = defineStore('risultati', {
  state: () => ({ filtri: vuoti(), righe: [], totale: 0, caricamento: false, esportazione: null }),
  actions: {
    params() {
      const p = {}
      for (const [k, v] of Object.entries(this.filtri)) {
        if (v === '' || v === null || v === false || (Array.isArray(v) && !v.length)) continue
        p[k] = v
      }
      return p
    },
    async cerca() {
      this.caricamento = true
      try {
        const r = await client.searchRecords(useCasoStore().corrente.case_id, this.params())
        this.righe = r.items
        this.totale = r.total
      } catch (e) {
        notificaErrore(e, 'Ricerca fallita')
      } finally {
        this.caricamento = false
      }
    },
    async esporta(opts = {}) {
      try {
        this.esportazione = await client.exportCase(useCasoStore().corrente.case_id, opts)
        return this.esportazione
      } catch (e) {
        notificaErrore(e, 'Export fallito')
      }
    },
    // Un <a href> non porta X-API-Key (401): si scarica il blob dal client e si salva da object URL.
    async scaricaFileExport(nome) {
      let url
      try {
        const e = this.esportazione
        const blob = await client.readExportFile(useCasoStore().corrente.case_id, e.export_id, nome)
        url = URL.createObjectURL(blob)
        const a = document.createElement('a')
        a.href = url
        a.download = nome
        document.body.appendChild(a)
        a.click()
        a.remove()
      } catch (e) {
        notificaErrore(e, 'Download fallito')
      } finally {
        if (url) URL.revokeObjectURL(url)
      }
    },
    // Cambiando un filtro si riparte dalla prima pagina.
    cambiaFiltro(parziale) {
      Object.assign(this.filtri, parziale, { offset: 0 })
      return this.cerca()
    },
    pagina(page, perPagina) {
      this.filtri.limit = perPagina
      this.filtri.offset = (page - 1) * perPagina
      return this.cerca()
    },
  },
})
