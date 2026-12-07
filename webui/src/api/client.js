import axios from 'axios'

// Chiave API letta da sessionStorage['tir_tes_api_key'] (la scrive lo store auth;
// il client NON dipende dallo store: resta l'unico punto di accesso al BE).
const CHIAVE_API = 'tir_tes_api_key'

export const api = axios.create({
  baseURL: '/api',
  // FastAPI vuole i parametri ripetuti (tipi=a&tipi=b), non tipi[]=a.
  paramsSerializer: { indexes: null },
})

api.interceptors.request.use((config) => {
  let chiave = null
  try {
    chiave = sessionStorage.getItem(CHIAVE_API)
  } catch {
    /* sessionStorage non disponibile */
  }
  // Non sovrascrive una chiave esplicita (es. validazione al login).
  if (chiave && !config.headers.has('X-API-Key')) config.headers.set('X-API-Key', chiave)
  return config
})

// Su 401 delega a un handler registrato dall'app (logout + redirect a /login).
let su401 = () => {}
export const setUnauthorizedHandler = (fn) => { su401 = fn }
api.interceptors.response.use(
  (r) => r,
  (err) => {
    if (err?.response?.status === 401) su401(err)
    return Promise.reject(err)
  },
)

const dati = (p) => p.then((r) => r.data)
const caso = (id) => `/cases/${encodeURIComponent(id)}`
// Codifica ogni segmento del path conservando gli slash: un nome con spazio/#/%/?
// romperebbe altrimenti la URL (es. "foto vacanze/a#1.png").
const codificaPath = (path) => String(path).split('/').map(encodeURIComponent).join('/')

export const client = {
  // Con `chiave` valida quella indicata senza salvarla (login).
  health: (chiave) =>
    dati(api.get('/health', chiave ? { headers: { 'X-API-Key': chiave } } : undefined)),

  listCases: () => dati(api.get('/cases')),
  createCase: (nome, caseId) =>
    dati(api.post('/cases', { name: nome, ...(caseId ? { case_id: caseId } : {}) })),
  getCase: (id) => dati(api.get(caso(id))),
  renameCase: (id, name) => dati(api.patch(caso(id), { name })),
  deleteCase: (id) => dati(api.delete(caso(id))),

  listEvidence: (id) => dati(api.get(`${caso(id)}/evidence`)),
  listFiles: (id, filtri = {}) => dati(api.get(`${caso(id)}/files`, { params: filtri })),
  searchRecords: (id, filtri = {}) => dati(api.get(`${caso(id)}/records`, { params: filtri })),
  readArtifact: (id, path) => dati(api.get(`${caso(id)}/artifacts/${codificaPath(path)}`, { responseType: 'blob' })),
  // Byte di una voce letti on-demand dall'evidenza (anteprima media): voce_id come
  // query param (contiene ':' e '/'); il paramsSerializer lo codifica correttamente.
  readEvidenceFile: (id, voceId) =>
    dati(api.get(`${caso(id)}/file`, { params: { voce_id: voceId }, responseType: 'blob' })),

  exportCase: (id, opts = {}) => dati(api.post(`${caso(id)}/exports`, opts)),
  getExport: (id, exportId) => dati(api.get(`${caso(id)}/exports/${encodeURIComponent(exportId)}`)),
  // Scarica un file dell'export come blob (passa dal client: porta X-API-Key).
  readExportFile: (id, exportId, filename) =>
    dati(api.get(
      `${caso(id)}/exports/${encodeURIComponent(exportId)}/files/${encodeURIComponent(filename)}`,
      { responseType: 'blob' },
    )),

  // Stima pre-estrazione: preview fa l'inventario (una volta, torna conteggi+stima); estimate
  // ricalcola solo la stima dai conteggi al variare di estrattori/thread (niente nuovo inventario).
  preview: (id, { input_path, config }) =>
    dati(api.post(`${caso(id)}/preview`, { input_path, config })),
  estimate: (id, { counts, config }) =>
    dati(api.post(`${caso(id)}/estimate`, { counts, config })),

  startJob: (id, { input_path, config }) =>
    dati(api.post(`${caso(id)}/jobs`, { input_path, config })),
  listJobs: (id) => dati(api.get(`${caso(id)}/jobs`)),
  getJob: (id, jobId) => dati(api.get(`${caso(id)}/jobs/${encodeURIComponent(jobId)}`)),
  pauseJob: (id, jobId, body) => dati(api.post(`${caso(id)}/jobs/${encodeURIComponent(jobId)}/pause`, body)),
  stopJob: (id, jobId, body) => dati(api.post(`${caso(id)}/jobs/${encodeURIComponent(jobId)}/stop`, body)),
  resumeJob: (id, jobId, body) => dati(api.post(`${caso(id)}/jobs/${encodeURIComponent(jobId)}/resume`, body)),

  fsRoots: () => dati(api.get('/fs/roots')),
  fsEntries: (path) => dati(api.get('/fs/entries', { params: { path } })),
}

export default client
