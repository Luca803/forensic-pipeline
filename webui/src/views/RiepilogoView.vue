<script setup>
// F12 - Cruscotto per-evidenza. I dati sono gia' tutti serviti da get_case (EvidenceInfo:
// meta device, record_counts_by_type, deleted_count, apps, date_min/max): qui si limitano a
// essere ASSEMBLATI in una scheda per dispositivo. Nessuna ri-estrazione, nessuna chiamata nuova
// oltre a get_case (list_evidence resta leggero, per questo si rilegge get_case da qui).
import { ref, computed, onMounted } from 'vue'
import { Notify } from 'quasar'
import { client } from '../api/client.js'
import { useCasoStore } from '../stores/caso.js'

const caso = useCasoStore()
const evidenze = ref([])
const caricamento = ref(true)

const totaleRecord = computed(() =>
  evidenze.value.reduce((s, e) => s + (e.record_count || 0), 0))

const basename = (p) => String(p || '').split(/[\\/]/).filter(Boolean).pop() || ''
const nomeDevice = (e) =>
  e.meta?.modello || e.meta?.device || e.meta?.nome || basename(e.percorso) || e.id
const tipiOrdinati = (e) =>
  Object.entries(e.record_counts_by_type || {}).sort((a, b) => b[1] - a[1])
const metaVoci = (e) =>
  Object.entries(e.meta || {}).filter(([, v]) => v !== null && v !== '' && typeof v !== 'object')

async function carica() {
  const id = caso.corrente?.case_id
  if (!id) { caricamento.value = false; return }
  caricamento.value = true
  try {
    const info = await client.getCase(id)
    evidenze.value = info?.evidence || []
  } catch (e) {
    Notify.create({
      type: 'negative',
      message: `Caricamento riepilogo fallito: ${e?.response?.data?.detail || e?.message || 'errore'}`,
    })
  } finally {
    caricamento.value = false
  }
}

onMounted(carica)
</script>

<template>
  <q-page padding>
    <div class="row items-center q-mb-md">
      <div class="text-h6">Riepilogo per dispositivo</div>
      <q-space />
      <div v-if="!caricamento" class="text-caption text-grey" data-testid="riepilogo-totali">
        {{ evidenze.length }} evidenze · {{ totaleRecord }} record
      </div>
    </div>

    <div v-if="caricamento" class="q-pa-md" data-testid="riepilogo-caricamento">
      <q-spinner size="2em" /> <span class="q-ml-sm">Carico il riepilogo…</span>
    </div>

    <q-banner v-else-if="!evidenze.length" rounded class="bg-grey-3" data-testid="riepilogo-vuoto">
      Nessuna evidenza nel caso: avvia un'estrazione per popolare il riepilogo.
    </q-banner>

    <div v-else class="row q-col-gutter-md">
      <div v-for="e in evidenze" :key="e.id" class="col-12 col-md-6">
        <q-card flat bordered data-testid="evidenza-card">
          <q-card-section class="q-pb-xs">
            <div class="row items-center no-wrap">
              <q-icon name="smartphone" size="sm" class="q-mr-sm" />
              <div class="text-subtitle1 ellipsis" data-testid="evidenza-nome">{{ nomeDevice(e) }}</div>
              <q-space />
              <q-badge v-if="e.cifrato" color="orange" label="cifrato" data-testid="evidenza-cifrato" />
            </div>
            <div class="text-caption text-grey ellipsis">
              {{ e.formato }}<span v-if="e.strato"> · {{ e.strato }}</span>
              <span v-if="e.adattatore"> · {{ e.adattatore }}</span>
            </div>
          </q-card-section>

          <q-card-section class="q-py-xs row items-center">
            <q-chip dense color="primary" text-color="white" icon="description"
                    :label="`${e.record_count} record`" data-testid="evidenza-record" />
            <q-chip v-if="e.deleted_count" dense color="grey-7" text-color="white" icon="delete"
                    :label="`${e.deleted_count} cancellati`" data-testid="evidenza-cancellati" />
            <q-chip v-if="e.date_min || e.date_max" dense outline icon="schedule"
                    :label="`${e.date_min || '—'} → ${e.date_max || '—'}`" data-testid="evidenza-date" />
          </q-card-section>

          <q-separator spaced />
          <q-card-section class="q-py-xs">
            <div class="text-caption text-grey q-mb-xs">Record per tipo</div>
            <div class="row q-gutter-xs" data-testid="evidenza-tipi">
              <q-chip v-for="[tipo, n] in tipiOrdinati(e)" :key="tipo" dense square outline
                      :label="`${tipo}: ${n}`" />
              <span v-if="!tipiOrdinati(e).length" class="text-caption text-grey">nessun record</span>
            </div>
          </q-card-section>

          <template v-if="e.apps?.length">
            <q-separator spaced />
            <q-card-section class="q-py-xs">
              <div class="text-caption text-grey q-mb-xs">App ({{ e.apps.length }})</div>
              <div class="row q-gutter-xs" data-testid="evidenza-app">
                <q-chip v-for="a in e.apps" :key="a" dense square :label="a" />
              </div>
            </q-card-section>
          </template>

          <template v-if="metaVoci(e).length">
            <q-separator spaced />
            <q-card-section class="q-py-xs" data-testid="evidenza-meta">
              <div v-for="[k, v] in metaVoci(e)" :key="k" class="row text-caption">
                <div class="col-4 text-grey ellipsis">{{ k }}</div>
                <div class="col-8 ellipsis">{{ v }}</div>
              </div>
            </q-card-section>
          </template>
        </q-card>
      </div>
    </div>
  </q-page>
</template>
