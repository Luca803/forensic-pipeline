import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import { Quasar, QLinearProgress } from 'quasar'
import BarraProgresso from './BarraProgresso.vue'

describe('BarraProgresso', () => {
  it('passa value a QLinearProgress e mostra percentuale ed etichetta', () => {
    const w = mount(BarraProgresso, {
      props: { value: 0.42, label: '42 / 100' },
      global: { plugins: [[Quasar, {}]] },
    })
    expect(w.findComponent(QLinearProgress).props('value')).toBeCloseTo(0.42)
    expect(w.text()).toContain('42%')
    expect(w.text()).toContain('42 / 100')
  })
})
