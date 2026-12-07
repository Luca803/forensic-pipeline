import { Quasar, Notify, Dialog } from 'quasar'
import '@quasar/extras/material-icons/material-icons.css'
import 'quasar/src/css/index.sass'

// Opzioni di installazione Quasar condivise (usate da main.js)
// config.dark: true → tema scuro attivo di default all'avvio
export const quasarOptions = { plugins: { Notify, Dialog }, config: { dark: true } }
export { Quasar }
