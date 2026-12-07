<script setup>
import { computed, onMounted } from 'vue'
import { useRisultatiStore } from '../stores/risultati.js'

const emit = defineEmits(['apri'])
const store = useRisultatiStore()

// Nome "parlante" del record: ultimo segmento del percorso (file), da
// provenienza/dati/voce_id. Serve a non avere righe tutte "media" senza nome.
function nomeFile(r) {
  const p = r.provenienza?.percorso || r.dati?.percorso || r.dati?.nome || r.voce_id || ''
  const parti = String(p).split(/[/\\:]/).filter(Boolean)
  return parti.length ? parti[parti.length - 1] : String(p)
}

const colonne = [
  { name: 'data', label: 'Data', field: 'data', align: 'left' },
  { name: 'tipo_record', label: 'Tipo', field: 'tipo_record', align: 'left' },
  { name: 'nome', label: 'Nome', field: nomeFile, align: 'left' },
  { name: 'estrattore', label: 'Estrattore', field: 'estrattore', align: 'left' },
  { name: 'app', label: 'App', field: (r) => r.dati?.app ?? '', align: 'left' },
  { name: 'interlocutore', label: 'Interlocutore', field: (r) => r.dati?.interlocutore ?? '', align: 'left' },
  // Per le chat il testo; per i media il mime; per gli errori il messaggio.
  { name: 'testo', label: 'Testo', field: (r) => r.dati?.testo ?? r.dati?.errore ?? r.dati?.mime ?? '', align: 'left' },
]
const paginazione = computed(() => ({
  page: Math.floor(store.filtri.offset / store.filtri.limit) + 1,
  rowsPerPage: store.filtri.limit,
  rowsNumber: store.totale,
}))
const onRequest = ({ pagination }) => store.pagina(pagination.page, pagination.rowsPerPage)
onMounted(() => store.cerca())
</script>

<template>
  <q-table
    flat bordered dense row-key="id" :rows="store.righe" :columns="colonne"
    :pagination="paginazione" :rows-per-page-options="[25, 50, 100]"
    :loading="store.caricamento" @request="onRequest"
  >
    <template #body="props">
      <q-tr
        :props="props"
        :class="{ 'riga-errore-bg': props.row.tipo_record === 'errore' }"
        :data-testid="props.row.tipo_record === 'errore' ? 'riga-errore' : 'riga'"
        class="cursor-pointer"
        @click="emit('apri', props.row)"
      >
        <q-td v-for="c in props.cols" :key="c.name" :props="props">
          <template v-if="c.name === 'tipo_record'">
            <q-icon v-if="c.value === 'errore'" name="error" color="negative" class="q-mr-xs" />
            <q-icon v-if="props.row.cancellato" name="delete" color="grey-7" class="q-mr-xs" />
          </template>
          {{ c.value }}
        </q-td>
      </q-tr>
    </template>
  </q-table>
</template>

<style scoped>
/* Righe d'errore: rosso translucido, leggibile sia in tema chiaro sia scuro
   (il testo mantiene il colore del tema, non forzato a bianco/nero). */
.riga-errore-bg {
  background-color: rgba(239, 83, 80, 0.22);
}
</style>
