import { defineStore } from 'pinia'

// Stessa chiave letta dall'interceptor di api/client.js.
const CHIAVE_API = 'tir_tes_api_key'

function leggi() {
  try {
    return sessionStorage.getItem(CHIAVE_API) || ''
  } catch {
    return ''
  }
}

export const useAuthStore = defineStore('auth', {
  state: () => ({ apiKey: leggi() }),
  getters: { isAuthenticated: (s) => !!s.apiKey },
  actions: {
    setKey(k) {
      this.apiKey = k
      try { sessionStorage.setItem(CHIAVE_API, k) } catch { /* storage non disponibile */ }
    },
    logout() {
      this.apiKey = ''
      try { sessionStorage.removeItem(CHIAVE_API) } catch { /* storage non disponibile */ }
    },
  },
})
