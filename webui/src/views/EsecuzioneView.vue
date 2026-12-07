<script setup>
// Vista "Esecuzione": segue un job (progresso, fasi, pausa/stop) e, dopo
// un'interruzione, ne propone la ripresa dal checkpoint (D1).
import { ref, computed, watch, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { useCasoStore } from '../stores/caso.js'
import { useJobStore } from '../stores/job.js'
import { client } from '../api/client.js'
import BarraProgresso from '../components/BarraProgresso.vue'
import AlberoFile from '../components/AlberoFile.vue'

const caso = useCasoStore()
const job = useJobStore()
const router = useRouter()

const ripristinabile = ref(null) // JobStatus interrotto trovato al mount (banner D1)
const voci = ref([]) // file per l'albero live durante INVENTORY
const totaleVoci = ref(0) // totale dei file noto al BE (per segnalare il troncamento a 1000)

const caseId = computed(() => caso.corrente?.case_id ?? null)
const stato = computed(() => job.corrente)
const fase = computed(() => stato.value?.phase ?? null)
const terminale = computed(() => ['COMPLETED', 'STOPPED', 'FAILED'].includes(stato.value?.state))
const inErrore = computed(() => stato.value?.state === 'FAILED')
// Job "vivo": mostra lo spinner accanto allo stato finché non è terminale.
const attivo = computed(() => !!stato.value && !terminale.value)
const completato = computed(() => stato.value?.state === 'COMPLETED')

function vediRisultati() {
  router.push({ name: 'risultati' })
}

const frazione = computed(() => {
  const tot = stato.value?.total_items || 0
  return tot > 0 ? (stato.value.processed_items || 0) / tot : 0
})
const etichettaBarra = computed(() =>
  stato.value ? `${stato.value.processed_items || 0} / ${stato.value.total_items || 0}` : '',
)

const COLORE_FASE = {
  DISCOVERY: 'blue-grey',
  INVENTORY: 'teal',
  EXTRACTION: 'primary',
  EXPORT: 'deep-purple',
  DELETED: 'orange',
  DONE: 'positive',
}
const coloreFase = computed(() => COLORE_FASE[fase.value] || 'grey')
// F2 opzione A: la fase DELETED (recupero cancellati in coda) con etichetta leggibile; le altre
// fasi mostrano il loro nome cosi' com'e'.
const ETICHETTA_FASE = { DELETED: 'Recupero cancellati' }
const etichettaFase = computed(() => ETICHETTA_FASE[fase.value] || fase.value)

async function caricaVoci() {
  if (!caseId.value) return
  try {
    const r = await client.listFiles(caseId.value, { limit: 1000 })
    voci.value = r?.items || []
    totaleVoci.value = r?.total ?? voci.value.length
  } catch {
    // l'albero mantiene le voci precedenti
  }
}

// Durante INVENTORY l'inventario cresce: a ogni avanzamento del polling ricarica
// i file cosi l'albero si riempie dal vivo.
watch(
  () => [fase.value, stato.value?.processed_items],
  () => {
    if (fase.value === 'INVENTORY') caricaVoci()
  },
)

// A estrazione COMPLETATA (transizione): aggiorna il caso cosi' i conteggi sono freschi (i filtri
// media/nota compaiono nei Risultati) e va in automatico al Riepilogo, senza dover cliccare.
watch(completato, async (ok) => {
  if (!ok) return
  try {
    if (caseId.value) await caso.apri(caseId.value)
  } catch { /* best-effort: il Riepilogo rilegge comunque get_case */ }
  router.push({ name: 'riepilogo' })
})

function pausa() {
  if (caseId.value && stato.value) job.pausa(caseId.value, stato.value.job_id)
}
function stop() {
  if (caseId.value && stato.value) job.stop(caseId.value, stato.value.job_id)
}

async function riprendi() {
  const j = ripristinabile.value
  ripristinabile.value = null
  if (j && caseId.value) await job.riprendi(caseId.value, j.job_id)
}

onMounted(async () => {
  // D1: nessun job in memoria (es. dopo crash/riapertura) -> cerca un'esecuzione
  // interrotta da riprendere. Se un job e gia in corso lo stiamo gia seguendo.
  if (!job.corrente && caseId.value) {
    const j = await job.jobRiprendibile(caseId.value)
    if (j) ripristinabile.value = j
  }
  if (fase.value === 'INVENTORY') caricaVoci()
})
</script>

<template>
  <q-page padding>
    <!-- D1: banner di ripresa dopo interruzione -->
    <q-banner
      v-if="ripristinabile"
      class="bg-warning text-dark q-mb-md"
      rounded
      data-testid="banner-riprendi"
    >
      Trovata un'estrazione interrotta (job {{ ripristinabile.job_id }}): puoi riprenderla dal punto
      di interruzione.
      <template #action>
        <q-btn flat color="dark" label="Riprendi" data-testid="riprendi" @click="riprendi" />
      </template>
    </q-banner>

    <div v-if="stato">
      <div class="row items-center q-gutter-sm q-mb-sm">
        <div class="text-h6 col">Esecuzione</div>
        <q-badge :color="coloreFase" :label="etichettaFase" data-testid="fase" />
        <q-chip dense :label="stato.state" data-testid="stato" />
        <q-spinner v-if="attivo" color="primary" size="1.4em" data-testid="spinner-attivo" />
      </div>

      <BarraProgresso :value="frazione" :label="etichettaBarra" />

      <div class="q-mt-sm text-body2">
        <div v-if="stato.current_evidence" data-testid="evidenza">
          Evidenza: {{ stato.current_evidence }}
        </div>
        <div v-if="stato.current_extractor" data-testid="estrattore">
          Estrattore: {{ stato.current_extractor }}
        </div>
        <div v-if="stato.current_item" class="text-caption text-grey ellipsis">
          {{ stato.current_item }}
        </div>
      </div>

      <!-- Errore non silenzioso -->
      <q-banner
        v-if="inErrore"
        class="bg-negative text-white q-mt-md"
        rounded
        data-testid="errore"
      >
        Estrazione fallita: {{ stato.last_error || 'errore sconosciuto' }}
      </q-banner>

      <div class="q-mt-md q-gutter-sm">
        <q-btn color="warning" label="Pausa" data-testid="pausa" :disable="terminale" @click="pausa" />
        <q-btn color="negative" label="Stop" data-testid="stop" :disable="terminale" @click="stop" />
        <q-btn
          v-if="terminale"
          color="positive"
          icon="table_view"
          label="Vedi risultati"
          data-testid="vedi-risultati"
          @click="vediRisultati"
        />
      </div>
    </div>
    <div v-else class="text-grey">Nessuna esecuzione in corso.</div>

    <q-separator class="q-my-md" />
    <div class="text-subtitle2 q-mb-sm">Struttura file</div>
    <div
      v-if="totaleVoci > 1000"
      class="text-caption text-grey q-mb-sm"
      data-testid="etichetta-troncamento"
    >primi {{ voci.length }} di {{ totaleVoci }} file</div>
    <AlberoFile :files="voci" />
  </q-page>
</template>
