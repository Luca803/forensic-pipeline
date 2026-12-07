<script setup>
import { computed } from 'vue'
import { useCasoStore } from '../stores/caso.js'
import AnteprimaMedia from './AnteprimaMedia.vue'

const props = defineProps({ record: { type: Object, default: null } })
const emit = defineEmits(['chiudi'])
const caso = useCasoStore()

const dati = computed(() => props.record?.dati || {})
// Il "contenuto" dell'elemento estratto (testo di nota/messaggio/documento) va mostrato in evidenza,
// separato dai metadati; le note protette lo hanno cifrato -> `protetta` senza testo.
const CONTENUTO_KEYS = ['testo', 'corpo', 'contenuto', 'messaggio', 'note']
const contenuto = computed(() => {
  for (const k of CONTENUTO_KEYS) {
    const v = dati.value[k]
    if (typeof v === 'string' && v.trim()) return v
  }
  return null
})
const protetta = computed(() => dati.value.protetta === true)
const campi = computed(() =>
  Object.entries(dati.value)
    .filter(([k]) => !CONTENUTO_KEYS.includes(k))
    .map(([k, v]) => [k, typeof v === 'object' && v !== null ? JSON.stringify(v) : String(v)]),
)
// Percorsi di artefatto: `dati.media` (stringa) e, negli allegati, voci con `path`/`percorso`.
const percorsi = computed(() => {
  const out = []
  if (typeof dati.value.media === 'string' && dati.value.media) out.push(dati.value.media)
  for (const a of Array.isArray(dati.value.allegati) ? dati.value.allegati : []) {
    const p = a && typeof a === 'object' ? a.path || a.percorso : null
    if (typeof p === 'string' && p) out.push(p)
  }
  return out
})

// Anteprima ON-DEMAND dai byte dell'evidenza: per i record con `voce_id` e un
// `dati.mime` di tipo immagine/video/audio/PDF (i byte non sono copiati nel caso).
const ANTEPRIMABILE = /^(image|video|audio)\/|^application\/pdf$/
const anteprimaByte = computed(() =>
  props.record?.voce_id && ANTEPRIMABILE.test(dati.value.mime || '') ? dati.value.mime : null,
)
</script>

<template>
  <q-dialog :model-value="!!record" @update:model-value="emit('chiudi')">
    <q-card style="min-width: 480px; max-width: 90vw" data-testid="dettaglio-record">
      <q-card-section>
        <div class="text-h6">{{ record?.tipo_record }}</div>
        <div class="text-caption">{{ record?.data }} · {{ record?.estrattore }}</div>
      </q-card-section>
      <q-card-section v-if="contenuto || protetta" data-testid="sezione-contenuto">
        <div class="text-overline text-grey-7 q-mb-xs">Contenuto estratto</div>
        <div v-if="protetta && !contenuto" class="contenuto-box text-grey" data-testid="contenuto-protetto">
          🔒 Protetto da password: il contenuto è cifrato e non disponibile.
        </div>
        <div v-else class="contenuto-box" data-testid="contenuto">{{ contenuto }}</div>
      </q-card-section>
      <q-card-section>
        <div v-for="[k, v] in campi" :key="k" class="row q-mb-xs" data-testid="campo">
          <div class="col-4 text-weight-bold">{{ k }}</div>
          <div class="col-8" style="white-space: pre-wrap; word-break: break-word">{{ v }}</div>
        </div>
      </q-card-section>
      <q-card-section v-if="anteprimaByte" data-testid="anteprima-byte">
        <AnteprimaMedia :case-id="caso.corrente.case_id" :voce-id="record.voce_id" :mime="anteprimaByte" />
      </q-card-section>
      <q-card-section v-for="p in percorsi" :key="p">
        <AnteprimaMedia :case-id="caso.corrente.case_id" :path="p" />
      </q-card-section>
      <q-card-actions align="right"><q-btn flat label="Chiudi" @click="emit('chiudi')" /></q-card-actions>
    </q-card>
  </q-dialog>
</template>

<style scoped>
/* Riquadro del contenuto estratto: sfondo leggermente diverso (funziona in chiaro e scuro) per
   distinguerlo dai metadati, e scrollbar quando il testo è lungo. */
.contenuto-box {
  background: rgba(127, 127, 127, 0.12);
  border: 1px solid rgba(127, 127, 127, 0.25);
  border-radius: 6px;
  padding: 12px;
  max-height: 40vh;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-word;
}
</style>
