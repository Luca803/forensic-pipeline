import { defineStore } from 'pinia'
import { client } from '../api/client.js'

// Il caso corrente è persistito in sessionStorage (come la chiave API): così un
// reload della pagina non perde il contesto e le rotte profonde restano usabili.
const CHIAVE_CASO = 'tir_tes_case_id'
const salvaId = (id) => { try { sessionStorage.setItem(CHIAVE_CASO, id) } catch { /* no storage */ } }
const leggiId = () => { try { return sessionStorage.getItem(CHIAVE_CASO) } catch { return null } }
const rimuoviId = () => { try { sessionStorage.removeItem(CHIAVE_CASO) } catch { /* no storage */ } }

// Solo stato UI: la logica di dominio resta nel BE.
export const useCasoStore = defineStore('caso', {
  state: () => ({ lista: [], corrente: null }),
  actions: {
    async carica() {
      this.lista = await client.listCases()
    },
    async crea(nome) {
      const nuovo = await client.createCase(nome)
      this.corrente = nuovo
      salvaId(nuovo.case_id)
      await this.carica()
      return nuovo
    },
    async apri(id) {
      const [caso, evidence] = await Promise.all([client.getCase(id), client.listEvidence(id)])
      this.corrente = { ...caso, evidence }
      salvaId(id)
      return this.corrente
    },
    async rinomina(id, nome) {
      await client.renameCase(id, nome)
      if (this.corrente?.case_id === id) this.corrente = { ...this.corrente, name: nome }
      await this.carica()
    },
    async elimina(id) {
      await client.deleteCase(id)
      if (this.corrente?.case_id === id) {
        this.corrente = null
        rimuoviId()
      }
      await this.carica()
    },
    // Dopo un reload lo stato in memoria è perso: se c'è un id salvato, ricarica il caso.
    // Best-effort: ritorna il caso corrente o null, senza mai lanciare.
    async assicuraCorrente() {
      if (this.corrente) return this.corrente
      const id = leggiId()
      if (!id) return null
      try {
        return await this.apri(id)
      } catch {
        return null
      }
    },
  },
})
