<script setup>
// Raccoglie input_path + PipelineConfig e li emette; mostra la stima dei tempi PRIMA di avviare.
import { ref, computed, watch } from 'vue'
import FolderBrowser from '../components/FolderBrowser.vue'
import { client } from '../api/client.js'
import { useCasoStore } from '../stores/caso.js'

const emit = defineEmits(['avvia'])
const caso = useCasoStore()

const ESTRATTORI = [
  ['extract_document_text', 'Testo dai documenti'],
  ['extract_app_dbs', 'Database delle app'],
  ['extract_deleted_sqlite', 'SQLite cancellati'],
  ['extract_windows_artifacts', 'Artefatti Windows'],
  ['extract_emails', 'Email'],
  ['extract_media_ocr', 'OCR immagini'],
  ['extract_media_vlm', 'VLM immagini'],
  ['run_carving', 'Carving'],
  ['run_plaso', 'Plaso (timeline)'],
]
const PRINCIPALI = ESTRATTORI.slice(0, 5).map(([k]) => k)

const opzioni = [
  { label: 'Solo struttura', value: 'struttura' },
  { label: 'Completa', value: 'completa' },
  { label: 'Personalizzato', value: 'custom' },
]

const inputPath = ref('')
const modo = ref('struttura')
const custom = ref(Object.fromEntries(ESTRATTORI.map(([k]) => [k, PRINCIPALI.includes(k)])))
const computeHashes = ref(true)
const autoExport = ref(false)
const workers = ref(4)          // thread di estrazione: più thread = più veloce (incide sui tempi)

const config = computed(() => {
  const flag = Object.fromEntries(
    ESTRATTORI.map(([k]) => [
      k,
      modo.value === 'custom' ? custom.value[k] : modo.value === 'completa' && PRINCIPALI.includes(k),
    ]),
  )
  return { ...flag, compute_hashes: computeHashes.value, auto_export: autoExport.value, max_workers: workers.value }
})

// Evidenze cifrate: password per-evidenza (ev_id -> password), SOLO in memoria, mai salvata su disco.
// Il motore risolve la password per `ev.id` (poi percorso/basename/"*"): qui si chiavetta per id.
const passwords = ref({})
const evidenze = ref([])
const cifrate = computed(() => evidenze.value.filter((e) => e.cifrato))

// config + eventuali password (aggiunte solo se inserite), per /preview e per l'avvio.
function configPieno() {
  const p = Object.fromEntries(Object.entries(passwords.value).filter(([, v]) => v && String(v).trim()))
  return Object.keys(p).length ? { ...config.value, passwords: p } : config.value
}

const avvia = () => emit('avvia', { input_path: inputPath.value, config: configPieno() })

// --- Stima pre-estrazione ---
// preview: inventario UNA volta (conteggi per estrattore) quando cambi evidenza; estimate: ricalcolo
// istantaneo solo della stima quando cambi estrattori/thread (niente nuovo inventario).
const counts = ref(null)
const stima = ref(null)
const statoStima = ref('') // '' | 'loading' | 'errore'

async function calcolaPreview() {
  const id = caso.corrente?.case_id
  if (!id || !inputPath.value) {
    counts.value = null; stima.value = null; evidenze.value = []; statoStima.value = ''
    return
  }
  statoStima.value = 'loading'
  try {
    const r = await client.preview(id, { input_path: inputPath.value, config: configPieno() })
    counts.value = r.counts
    stima.value = r.stima
    evidenze.value = r.evidenze || []
    statoStima.value = ''
  } catch {
    counts.value = null; stima.value = null; statoStima.value = 'errore'
  }
}

let timer = null
function ricalcolaStima() {
  const id = caso.corrente?.case_id
  if (!id || !counts.value) return
  clearTimeout(timer)
  timer = setTimeout(async () => {
    try {
      stima.value = await client.estimate(id, { counts: counts.value, config: config.value })
    } catch { /* mantiene la stima precedente */ }
  }, 200)
}

watch(inputPath, calcolaPreview)
watch(config, () => { if (counts.value) ricalcolaStima() })
// Password cambiata -> ri-inventario (sblocca l'evidenza cifrata e aggiorna conteggi/stima).
let timerPw = null
watch(passwords, () => {
  if (!inputPath.value) return
  clearTimeout(timerPw)
  timerPw = setTimeout(calcolaPreview, 400)
}, { deep: true })
</script>

<template>
  <q-page padding>
    <div class="text-h6">Scegli l'evidenza</div>
    <FolderBrowser :selezionato="inputPath" @seleziona="(p) => (inputPath = p)" />
    <q-banner v-if="inputPath" class="bg-positive text-white q-my-sm" data-testid="percorso">
      <template #avatar><q-icon name="check_circle" /></template>
      Evidenza selezionata: {{ inputPath }}
    </q-banner>
    <div v-else class="text-grey q-my-sm" data-testid="percorso">
      Nessuna evidenza selezionata — scegli un file o una cartella qui sopra.
    </div>

    <div v-if="cifrate.length" class="q-my-sm" data-testid="password-cifrate">
      <div class="text-caption text-grey q-mb-xs">🔒 Evidenze cifrate: inserisci la password per sbloccarle</div>
      <div v-for="e in cifrate" :key="e.id" class="row items-center q-gutter-sm q-mb-xs">
        <q-icon :name="e.errore ? 'lock' : 'lock_open'" :color="e.errore ? 'orange' : 'positive'" />
        <span class="text-caption ellipsis" style="max-width: 300px">{{ e.formato }} — {{ e.id }}</span>
        <q-input
          v-model="passwords[e.id]"
          type="password"
          dense
          outlined
          label="Password"
          style="width: 220px"
          data-testid="password-input"
        />
      </div>
    </div>

    <q-option-group v-model="modo" :options="opzioni" type="radio" inline />
    <div v-if="modo === 'custom'">
      <q-toggle
        v-for="[k, label] in ESTRATTORI"
        :key="k"
        v-model="custom[k]"
        :label="label"
        :data-testid="k"
      />
    </div>
    <div>
      <q-toggle v-model="computeHashes" label="Calcola hash" />
      <q-toggle v-model="autoExport" label="Esporta automaticamente" />
    </div>
    <div class="row items-center q-gutter-sm q-mt-sm">
      <q-select
        v-model="workers"
        :options="[1, 2, 4, 8, 16]"
        label="Thread"
        dense
        outlined
        style="width: 110px"
        data-testid="thread"
      />
      <span class="text-caption text-grey">più thread = estrazione più veloce (incide sui tempi)</span>
    </div>
    <div class="q-mt-sm" data-testid="stima">
      <span v-if="statoStima === 'loading'" class="text-caption text-grey">
        <q-spinner size="1em" class="q-mr-xs" />Calcolo stima…
      </span>
      <span v-else-if="stima && stima.sec_max > 0" class="text-caption">
        ⏱ Stima: ~{{ stima.testo_min }}–{{ stima.testo_max }}<span v-if="stima.dominante"> · dominata da «{{ stima.dominante }}»<span v-if="stima.n_dominante"> ({{ stima.n_dominante }} voci)</span></span> · molto approssimativa
      </span>
    </div>
    <q-btn
      color="primary"
      label="Avvia"
      data-testid="avvia"
      :disable="!inputPath"
      @click="avvia"
    />
  </q-page>
</template>
