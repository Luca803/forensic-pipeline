import { createApp } from 'vue'
import { createPinia } from 'pinia'
import { Quasar, quasarOptions } from './quasar.js'
import router from './router.js'
import App from './App.vue'
import { setUnauthorizedHandler } from './api/client.js'
import { gestisci401 } from './api/auth401.js'
import { useAuthStore } from './stores/auth.js'

const pinia = createPinia()
const app = createApp(App).use(Quasar, quasarOptions).use(pinia).use(router)
setUnauthorizedHandler(gestisci401(router, useAuthStore(pinia)))
app.mount('#app')
