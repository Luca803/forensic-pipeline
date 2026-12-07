<script setup>
import { computed } from 'vue'
import { useRisultatiStore } from '../stores/risultati.js'
import { useCasoStore } from '../stores/caso.js'

const store = useRisultatiStore()
const caso = useCasoStore()
// Le chip categoria derivano dai tipi_record realmente presenti nel caso
// (record_counts_by_type: tipo_record -> conteggio), non da una lista indovinata:
// niente chip "file" (0 righe) e compaiono i tipi reali. Ordinate per frequenza.
const categorie = computed(() =>
  Object.entries(caso.corrente?.record_counts_by_type || {})
    .filter(([, n]) => n > 0)
    .sort((a, b) => b[1] - a[1])
    .map(([tipo, n]) => ({ tipo, n })),
)
const direzioni = [
  { label: 'Tutte', value: null },
  { label: 'Inviati', value: 'inviati' },
  { label: 'Ricevuti', value: 'ricevuti' },
  { label: 'Perse', value: 'perse' },
]

function toggleTipo(t) {
  const tipi = store.filtri.tipi.includes(t)
    ? store.filtri.tipi.filter((x) => x !== t)
    : [...store.filtri.tipi, t]
  store.cambiaFiltro({ tipi })
}
const imposta = (campo) => (v) => store.cambiaFiltro({ [campo]: v ?? '' })
</script>

<template>
  <div class="column q-gutter-sm">
    <div class="row items-center q-gutter-sm">
      <q-input
        :model-value="store.filtri.q" dense outlined clearable debounce="300"
        label="Cerca (testo)" class="col" data-testid="ricerca"
        @update:model-value="(v) => imposta('q')(v)"
      />
      <q-toggle
        :model-value="store.filtri.solo_cancellati" label="🗑️ solo cancellati"
        data-testid="solo-cancellati"
        @update:model-value="(v) => store.cambiaFiltro({ solo_cancellati: v })"
      />
    </div>
    <div class="row q-gutter-xs" data-testid="categorie">
      <q-chip
        v-for="c in categorie" :key="c.tipo" clickable
        :color="store.filtri.tipi.includes(c.tipo) ? 'primary' : undefined"
        :text-color="store.filtri.tipi.includes(c.tipo) ? 'white' : undefined"
        :data-testid="`chip-${c.tipo}`" @click="toggleTipo(c.tipo)"
      >
        {{ c.tipo }}
        <q-badge color="white" text-color="primary" class="q-ml-xs" :label="c.n" />
      </q-chip>
    </div>
    <q-expansion-item label="Filtri avanzati" dense>
      <div class="row q-gutter-sm q-pa-sm">
        <q-input :model-value="store.filtri.data_da" dense outlined type="date" label="Da" @update:model-value="(v) => imposta('data_da')(v)" />
        <q-input :model-value="store.filtri.data_a" dense outlined type="date" label="A" @update:model-value="(v) => imposta('data_a')(v)" />
        <q-input :model-value="store.filtri.app" dense outlined label="App" @update:model-value="(v) => imposta('app')(v)" />
        <q-input :model-value="store.filtri.interlocutore" dense outlined label="Interlocutore" @update:model-value="(v) => imposta('interlocutore')(v)" />
        <q-select
          :model-value="store.filtri.direzione" :options="direzioni" emit-value map-options
          dense outlined label="Direzione" style="min-width: 140px"
          @update:model-value="(v) => store.cambiaFiltro({ direzione: v })"
        />
        <q-toggle
          :model-value="store.filtri.con_allegati_media" label="con allegati/media"
          @update:model-value="(v) => store.cambiaFiltro({ con_allegati_media: v })"
        />
      </div>
    </q-expansion-item>
  </div>
</template>
