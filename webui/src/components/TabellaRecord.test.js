import { describe, it, expect, beforeEach, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { Quasar, QLayout, QTable } from 'quasar'
import { h } from 'vue'
import { client } from '../api/client.js'
import { useCasoStore } from '../stores/caso.js'
import { useRisultatiStore } from '../stores/risultati.js'
import TabellaRecord from './TabellaRecord.vue'

let sp, store
function monta(righe = []) {
  const pinia = createPinia()
  setActivePinia(pinia)
  useCasoStore().corrente = { case_id: 'c1' }
  store = useRisultatiStore()
  store.righe = righe
  store.totale = 120
  sp = vi.spyOn(client, 'searchRecords').mockResolvedValue({ total: 120, items: [] })
  return mount({ render: () => h(QLayout, () => h(TabellaRecord)) }, {
    global: { plugins: [pinia, [Quasar, {}]] },
  })
}
beforeEach(() => vi.restoreAllMocks())

describe('TabellaRecord', () => {
  it('usa la paginazione server (rows-number = totale)', () => {
    const w = monta()
    expect(w.findComponent(QTable).props('pagination').rowsNumber).toBe(120)
  })

  it('il cambio pagina passa limit/offset', async () => {
    const w = monta()
    w.findComponent(QTable).vm.$emit('request', { pagination: { page: 2, rowsPerPage: 50 } })
    await new Promise((r) => setTimeout(r, 0))
    expect(sp.mock.calls.at(-1)[1]).toMatchObject({ limit: 50, offset: 50 })
  })

  it('mostra il nome-file dei record media (non solo "media")', () => {
    const w = monta([
      {
        id: 'm1',
        tipo_record: 'media',
        estrattore: 'media',
        provenienza: { percorso: 'Dump/system/etc/res/images/charger/battery_fail.png' },
        dati: { mime: 'image/png', percorso: '/evidenze/x.zip:Dump/.../battery_fail.png' },
      },
    ])
    expect(w.text()).toContain('battery_fail.png')
    expect(w.text()).toContain('image/png')
  })

  it('i record di tipo errore sono distinguibili', () => {
    const w = monta([
      { id: 'a', tipo_record: 'messaggio', estrattore: 'x', dati: {} },
      { id: 'b', tipo_record: 'errore', estrattore: 'x', dati: { errore: 'boom' } },
    ])
    expect(w.find('[data-testid="riga-errore"]').exists()).toBe(true)
    expect(w.findAll('[data-testid="riga-errore"]')).toHaveLength(1)
  })
})
