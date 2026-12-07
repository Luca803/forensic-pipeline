import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import { Quasar, QTree } from 'quasar'
import AlberoFile from './AlberoFile.vue'

const monta = (files) =>
  mount(AlberoFile, { props: { files, espandiTutto: true }, global: { plugins: [[Quasar, {}]] } })
const f = (id, percorso, extra = {}) => ({ id, evidenza_id: 'ev1', percorso, tipo: 'file', ...extra })

describe('AlberoFile', () => {
  it('mostra un messaggio quando non ci sono file', () => {
    expect(monta([]).find('[data-testid="albero-vuoto"]').exists()).toBe(true)
  })

  it('costruisce l\'albero dai percorsi (evidenza > cartelle > file)', () => {
    const w = monta([f('1', '/a/b.txt'), f('2', '/a/c.txt'), f('3', '/d.txt')])
    const nodi = w.findComponent(QTree).props('nodes')
    expect(nodi).toHaveLength(1)
    expect(nodi[0].label).toBe('ev1')
    const [a, d] = nodi[0].children
    expect(a.label).toBe('a')
    expect(a.children.map((c) => c.label)).toEqual(['b.txt', 'c.txt'])
    expect(d.label).toBe('d.txt')
  })

  it('mostra i conteggi per cartella', () => {
    const w = monta([f('1', '/a/b.txt'), f('2', '/a/x/c.txt'), f('3', '/d.txt')])
    const nodi = w.findComponent(QTree).props('nodes')
    expect(nodi[0].count).toBe(3)
    expect(nodi[0].children[0].count).toBe(2)
    expect(w.find('[data-testid="conteggio"]').exists()).toBe(true)
  })

  it('badge 🗑️ per cancellato e 🔒 per cifrato', () => {
    const w = monta([f('1', '/a.txt', { cancellato: true }), f('2', '/b.txt', { cifrato: true }), f('3', '/c.txt')])
    expect(w.findAll('[data-testid="badge-cancellato"]')).toHaveLength(1)
    expect(w.find('[data-testid="badge-cancellato"]').text()).toBe('🗑️')
    expect(w.findAll('[data-testid="badge-cifrato"]')).toHaveLength(1)
    expect(w.find('[data-testid="badge-cifrato"]').text()).toBe('🔒')
  })

  it('colora utile vs scartabile', () => {
    const w = monta([f('1', '/u.txt', { utilita: 'utile' }), f('2', '/s.txt', { utilita: 'scartabile' })])
    expect(w.find('[data-testid="nodo-1"]').classes()).toContain('text-positive')
    expect(w.find('[data-testid="nodo-2"]').classes()).toContain('text-grey')
  })

  it('icona per categoria', () => {
    const w = monta([f('1', '/m.jpg', { categoria: 'immagine' })])
    expect(w.find('[data-testid="nodo-1"] .q-icon').text()).toBe('image')
  })

  it("una riga tipo:'cartella' non crea una foglia-file duplicata", () => {
    const w = monta([
      { id: 'd1', evidenza_id: 'ev1', percorso: '/a/b', tipo: 'cartella' },
      f('f1', '/a/b/c.txt'),
    ])
    const nodi = w.findComponent(QTree).props('nodes')
    const a = nodi[0].children.find((c) => c.label === 'a')
    const b = a.children.filter((c) => c.label === 'b')
    // 'b' compare una sola volta, come cartella (ha figli), non come foglia duplicata
    expect(b).toHaveLength(1)
    expect(b[0].dir).toBe(true)
    expect(b[0].children.map((c) => c.label)).toEqual(['c.txt'])
    // la cartella è esclusa dai conteggi file: conta solo c.txt
    expect(a.count).toBe(1)
  })

  it("tratta 'link' come non-file (nessuna foglia, escluso dai conteggi)", () => {
    const w = monta([
      { id: 'l1', evidenza_id: 'ev1', percorso: '/a/collegamento', tipo: 'link' },
      f('f1', '/a/vero.txt'),
    ])
    const nodi = w.findComponent(QTree).props('nodes')
    const a = nodi[0].children.find((c) => c.label === 'a')
    // nessuna foglia-file per il link (la foglia ha nodeKey 'f:...'): resta solo vero.txt
    const foglie = a.children.filter((c) => c.id)
    expect(foglie.map((c) => c.label)).toEqual(['vero.txt'])
    expect(a.count).toBe(1)
  })
})
