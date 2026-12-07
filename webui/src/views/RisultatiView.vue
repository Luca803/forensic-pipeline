<script setup>
import { ref, watch, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { Notify } from 'quasar'
import FiltriRicerca from '../components/FiltriRicerca.vue'
import TabellaRecord from '../components/TabellaRecord.vue'
import AlberoFile from '../components/AlberoFile.vue'
import DettaglioRecord from '../components/DettaglioRecord.vue'
import { useRisultatiStore } from '../stores/risultati.js'
import { client } from '../api/client.js'
import { useCasoStore } from '../stores/caso.js'
import { useJobStore } from '../stores/job.js'

// Mai tutto in una chiamata: l'albero puo' avere ~125k voci, si pagina a blocchi.
const BLOCCO = 500

const router = useRouter()
const caso = useCasoStore()
const risultati = useRisultatiStore()
const job = useJobStore()
const selezionato = ref(null)
const FILE_EXPORT = ['documenti.jsonl', 'albero.md', 'manifest.json']
const albero = ref(false)
const files = ref([])
const totale = ref(0)
const caricamento = ref(false)
const ripresaInCorso = ref(false) // evita doppie riprese col doppio click
const ripristinabile = ref(null) // JobStatus interrotto trovato al mount (banner D1)

async function carica(reset = false) {
  const id = caso.corrente?.case_id
  if (!id || caricamento.value) return
  if (reset) { files.value = []; totale.value = 0 }
  caricamento.value = true
  try {
    const r = await client.listFiles(id, { limit: BLOCCO, offset: files.value.length })
    files.value = [...files.value, ...(r?.items || [])]
    totale.value = r?.total ?? files.value.length
  } catch (e) {
    // Errore non silenzioso: senza questo il toggle "Albero" sembrerebbe un freeze.
    Notify.create({
      type: 'negative',
      message: `Caricamento file fallito: ${e?.response?.data?.detail || e?.message || 'errore'}`,
    })
  } finally {
    caricamento.value = false
  }
}

// D1: la ripresa dopo crash deve essere raggiungibile anche riaprendo un caso
// (CasiView.apri -> Risultati, che non passa da Esecuzione). Riprende dal checkpoint
// e porta alla vista Esecuzione per seguire l'avanzamento.
async function riprendiInterrotto() {
  const j = ripristinabile.value
  const id = caso.corrente?.case_id
  if (!j || !id || ripresaInCorso.value) return
  ripresaInCorso.value = true
  try {
    await job.riprendi(id, j.job_id)
    ripristinabile.value = null
    router.push({ name: 'esecuzione' })
  } catch {
    // lo store job ha gia notificato l'errore; il banner resta per riprovare
  } finally {
    ripresaInCorso.value = false
  }
}

onMounted(async () => {
  // Nessun job gia in corso (es. dopo crash/riapertura) -> cerca un'esecuzione
  // interrotta da riprendere, cosi il banner «Riprendi» è raggiungibile da qui.
  const id = caso.corrente?.case_id
  if (id && !job.corrente) {
    const j = await job.jobRiprendibile(id)
    if (j) ripristinabile.value = j
  }
})

watch(albero, (v) => { if (v && !files.value.length) carica(true) })

// Cambio caso (es. riapertura di un altro caso): azzera i file/albero cosi
// non restano voci del caso precedente; ricarica se l'albero e' aperto.
watch(() => caso.corrente?.case_id, () => {
  files.value = []
  totale.value = 0
  if (albero.value) carica(true)
})
</script>

<template>
  <q-page padding>
    <!-- D1: ripresa dopo interruzione, raggiungibile anche riaprendo un caso -->
    <q-banner
      v-if="ripristinabile"
      class="bg-warning text-dark q-mb-md"
      rounded
      data-testid="banner-riprendi"
    >
      Trovata un'estrazione interrotta (job {{ ripristinabile.job_id }}): puoi riprenderla dal punto
      di interruzione.
      <template #action>
        <q-btn flat color="dark" label="Riprendi" data-testid="riprendi" :disable="ripresaInCorso" @click="riprendiInterrotto" />
      </template>
    </q-banner>
    <div class="row items-center q-mb-md">
      <span class="q-mr-sm">Tabella</span>
      <q-toggle v-model="albero" data-testid="toggle-vista" />
      <span>Albero</span>
      <q-space />
      <q-btn label="Export" icon="download" flat data-testid="btn-export" @click="risultati.esporta({})" />
    </div>
    <div v-if="risultati.esportazione" class="q-mb-md" data-testid="esito-export">
      <div class="text-caption">Export {{ risultati.esportazione.export_id }}</div>
      <div v-for="f in FILE_EXPORT" :key="f" class="row items-center">
        <q-btn flat dense no-caps :label="f" :data-testid="'scarica-' + f" @click="risultati.scaricaFileExport(f)" />
        <span class="text-caption q-ml-sm">{{ risultati.esportazione.sha256?.[f] }}</span>
      </div>
    </div>
    <template v-if="!albero">
      <FiltriRicerca />
      <TabellaRecord class="q-mt-md" @apri="selezionato = $event" />
      <DettaglioRecord :record="selezionato" @chiudi="selezionato = null" />
    </template>
    <div v-else data-testid="pannello-albero">
      <AlberoFile :files="files" />
      <div class="q-mt-md row items-center">
        <span class="text-caption q-mr-md" data-testid="conteggio-caricati">{{ files.length }} / {{ totale }}</span>
        <span
          v-if="files.length < totale"
          class="text-caption q-mr-md text-grey"
          data-testid="etichetta-troncamento"
        >mostrati {{ files.length }} di {{ totale }} file</span>
        <q-btn
          v-if="files.length < totale"
          label="Carica altri"
          flat
          :loading="caricamento"
          data-testid="carica-altri"
          @click="carica()"
        />
      </div>
    </div>
  </q-page>
</template>
