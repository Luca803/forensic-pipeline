import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from './stores/auth.js'
import { useCasoStore } from './stores/caso.js'

// Viste segnaposto: le viste reali arrivano nei task successivi
const view = (nome) => () => import(`./views/${nome}View.vue`)

export const routes = [
  { path: '/', redirect: '/login' },
  { path: '/login', name: 'login', component: view('Login') },
  { path: '/casi', name: 'casi', component: view('Casi') },
  { path: '/apri', name: 'apri', component: view('ApriConfig') },
  { path: '/esecuzione', name: 'esecuzione', component: view('Esecuzione') },
  { path: '/risultati', name: 'risultati', component: view('Risultati') },
  { path: '/riepilogo', name: 'riepilogo', component: view('Riepilogo') },
]

const router = createRouter({ history: createWebHistory(), routes })

// Rotte che hanno senso solo con un caso corrente (le altre: login, casi).
const SENZA_CASO = new Set(['login', 'casi'])

// Senza chiave si può stare solo su /login.
router.beforeEach((to) => {
  if (to.path !== '/login' && !useAuthStore().isAuthenticated) return '/login'
})

// Rotte profonde: dopo un reload lo stato Pinia è perso -> ripristina il caso da
// sessionStorage; se non è ripristinabile, rimanda a /casi invece di fallire muto.
router.beforeEach(async (to) => {
  if (SENZA_CASO.has(to.name)) return true
  if (!(await useCasoStore().assicuraCorrente())) return { name: 'casi' }
  return true
})

export default router
