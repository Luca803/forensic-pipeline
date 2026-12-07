// jsdom non fornisce ResizeObserver, richiesto da QLayout
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
}

// Installa Quasar con Notify su un'app usa-e-getta: Notify e' un singleton, quindi
// Notify.create diventa disponibile anche nei test di unita' degli store (che non
// montano un'app Quasar ma ora usano Notify per segnalare gli errori API).
import { createApp } from 'vue'
import { Quasar, Notify } from 'quasar'
createApp({ render: () => null }).use(Quasar, { plugins: { Notify } })
