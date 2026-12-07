<template>
  <q-page padding>
    <div class="row items-center q-mb-md">
      <div class="text-h5 col">Casi</div>
      <q-btn data-test="nuovo" color="primary" label="Nuovo caso" @click="dialogo = true" />
    </div>
    <div v-if="errore" class="text-negative q-mb-sm">{{ errore }}</div>
    <q-table
      flat
      bordered
      row-key="case_id"
      :rows="caso.lista"
      :columns="colonne"
      :pagination="{ rowsPerPage: 0 }"
      hide-bottom
      no-data-label="Nessun caso"
      @row-click="(_, riga) => apri(riga.case_id)"
    >
      <template #body-cell-azioni="props">
        <q-td :props="props" class="text-right">
          <q-btn
            flat
            dense
            round
            icon="edit"
            data-test="rinomina"
            @click.stop="apriRinomina(props.row)"
          >
            <q-tooltip>Rinomina</q-tooltip>
          </q-btn>
          <q-btn
            flat
            dense
            round
            color="negative"
            icon="delete"
            data-test="elimina"
            @click.stop="apriElimina(props.row)"
          >
            <q-tooltip>Elimina</q-tooltip>
          </q-btn>
        </q-td>
      </template>
    </q-table>

    <!-- Rinomina caso -->
    <q-dialog v-model="dialogoRinomina">
      <q-card style="min-width: 22rem">
        <q-card-section class="text-h6">Rinomina caso</q-card-section>
        <q-card-section>
          <q-input
            v-model="nuovoNome"
            data-test="nuovo-nome"
            label="Nuovo nome"
            outlined
            autofocus
            @keyup.enter="rinomina"
          />
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Annulla" v-close-popup />
          <q-btn
            data-test="conferma-rinomina"
            color="primary"
            label="Rinomina"
            :disable="!nuovoNome.trim()"
            @click="rinomina"
          />
        </q-card-actions>
      </q-card>
    </q-dialog>

    <!-- Conferma eliminazione (azione distruttiva) -->
    <q-dialog v-model="dialogoElimina">
      <q-card style="min-width: 22rem">
        <q-card-section class="text-h6">Elimina caso</q-card-section>
        <q-card-section>
          Eliminare il caso «{{ bersaglio?.name }}»? L'operazione è irreversibile e cancella i
          dati estratti.
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Annulla" v-close-popup />
          <q-btn
            data-test="conferma-elimina"
            color="negative"
            label="Elimina"
            @click="elimina"
          />
        </q-card-actions>
      </q-card>
    </q-dialog>

    <q-dialog v-model="dialogo">
      <q-card style="min-width: 22rem">
        <q-card-section class="text-h6">Nuovo caso</q-card-section>
        <q-card-section>
          <q-input v-model="nome" data-test="nome" label="Nome del caso" outlined autofocus />
        </q-card-section>
        <q-card-actions align="right">
          <q-btn flat label="Annulla" v-close-popup />
          <q-btn
            data-test="conferma"
            color="primary"
            label="Crea"
            :disable="!nome.trim() || creazioneInCorso"
            :loading="creazioneInCorso"
            @click="crea"
          />
        </q-card-actions>
      </q-card>
    </q-dialog>
  </q-page>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useCasoStore } from '../stores/caso.js'

const router = useRouter()
const caso = useCasoStore()
const dialogo = ref(false)
const nome = ref('')
const errore = ref('')
const creazioneInCorso = ref(false) // evita doppio submit / casi duplicati

const dialogoRinomina = ref(false)
const dialogoElimina = ref(false)
const bersaglio = ref(null) // riga su cui agisce il dialog aperto
const nuovoNome = ref('')

const colonne = [
  { name: 'name', label: 'Nome', field: 'name', align: 'left' },
  { name: 'ev', label: 'Evidenze', field: 'evidence_count', align: 'right' },
  { name: 'file', label: 'File', field: 'file_count', align: 'right' },
  { name: 'rec', label: 'Record', field: 'record_count', align: 'right' },
  { name: 'data', label: 'Creato', field: 'created_at', align: 'left' },
  { name: 'azioni', label: '', field: 'case_id', align: 'right' },
]

async function esegui(fn) {
  errore.value = ''
  try {
    await fn()
  } catch (e) {
    errore.value = e?.response?.data?.detail || e?.message || 'Errore'
  }
}

onMounted(() => esegui(() => caso.carica()))

// Nuovo caso: servono ancora evidenze/estrazione -> ApriConfig.
// Guard: una sola creazione in volo per evitare submit doppi/casi duplicati.
const crea = () => {
  if (creazioneInCorso.value) return
  creazioneInCorso.value = true
  return esegui(async () => {
    try {
      await caso.crea(nome.value.trim())
      dialogo.value = false
      nome.value = ''
      await router.push({ name: 'apri' })
    } finally {
      creazioneInCorso.value = false
    }
  })
}

// Caso esistente: ha già dati -> Risultati.
const apri = (id) =>
  esegui(async () => {
    await caso.apri(id)
    await router.push({ name: 'risultati' })
  })

// --- Rinomina ---
function apriRinomina(riga) {
  bersaglio.value = riga
  nuovoNome.value = riga.name || ''
  dialogoRinomina.value = true
}
const rinomina = () => {
  const n = nuovoNome.value.trim()
  if (!n || !bersaglio.value) return
  return esegui(async () => {
    await caso.rinomina(bersaglio.value.case_id, n)
    dialogoRinomina.value = false
  })
}

// --- Elimina (con conferma: azione distruttiva) ---
function apriElimina(riga) {
  bersaglio.value = riga
  dialogoElimina.value = true
}
const elimina = () => {
  if (!bersaglio.value) return
  return esegui(async () => {
    await caso.elimina(bersaglio.value.case_id)
    dialogoElimina.value = false
  })
}
</script>
