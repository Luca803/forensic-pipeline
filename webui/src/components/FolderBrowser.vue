<script setup>
// Naviga le radici consentite (jail lato BE). Due azioni distinte e chiare:
//  - cliccare una CARTELLA la apre (navigazione); cliccare un FILE lo seleziona;
//  - il pulsante «Seleziona» sceglie QUELLA voce (file o cartella) come evidenza.
// La voce attualmente scelta (prop `selezionato`) è evidenziata.
import { ref, computed, onMounted } from 'vue'
import { client } from '../api/client.js'

const props = defineProps({ selezionato: { type: String, default: '' } })
const emit = defineEmits(['seleziona'])
const voci = ref([]) // [{name, path, is_dir, size}]
const corrente = ref(null) // null = elenco radici
const radiciPaths = ref([]) // path delle radici consentite (per capire se siamo su una radice)
const errore = ref('')

const msg = (e) => e?.response?.data?.detail || e?.message || 'Errore'

async function carica(fn, path) {
  errore.value = ''
  try {
    const r = await fn()
    if (path === null) {
      voci.value = r.map((x) => ({ ...x, is_dir: true }))
      radiciPaths.value = r.map((x) => x.path)
    } else {
      voci.value = r
    }
    corrente.value = path
  } catch (e) {
    errore.value = msg(e)
  }
}

const radici = () => carica(() => client.fsRoots(), null)
const apri = (path) => carica(() => client.fsEntries(path), path)
// Click sulla riga: cartella -> apre; file -> seleziona (scorciatoia comoda).
const clic = (v) => (v.is_dir ? apri(v.path) : emit('seleziona', v.path))
// Pulsante «Seleziona»: sceglie la voce com'è (anche una cartella), senza entrarci.
const scegli = (v) => emit('seleziona', v.path)

// Padre di un path POSIX: toglie l'ultimo segmento (e gli slash finali).
const padre = (p) => {
  const i = String(p).replace(/\/+$/, '').lastIndexOf('/')
  return i <= 0 ? '/' : p.slice(0, i)
}
// "Su di un livello" ha senso solo dentro una cartella che non sia una radice consentita.
const mostraSu = computed(() => !!corrente.value && !radiciPaths.value.includes(corrente.value))
const su = () => { if (mostraSu.value) apri(padre(corrente.value)) }

// Icona per tipo: cartella / link (se il BE lo segnala) / file generico.
const icona = (v) => (v.is_dir ? 'folder' : (v.is_link || v.is_symlink ? 'link' : 'description'))

// Dimensione leggibile stile italiano ("1,2 MB"); vuota per le cartelle (size null).
const UNITA = ['B', 'KB', 'MB', 'GB', 'TB', 'PB']
function dimensione(n) {
  if (n == null) return ''
  let v = n
  let i = 0
  while (v >= 1024 && i < UNITA.length - 1) { v /= 1024; i++ }
  const testo = i === 0 ? String(v) : v.toFixed(1).replace('.', ',')
  return `${testo} ${UNITA[i]}`
}

onMounted(radici)
</script>

<template>
  <div>
    <div class="row items-center q-gutter-sm">
      <q-btn flat dense icon="home" label="Radici" data-testid="radici" @click="radici" />
      <q-btn
        v-if="mostraSu"
        flat
        dense
        icon="arrow_upward"
        label="Su di un livello"
        data-testid="su"
        @click="su"
      />
      <span v-if="corrente" class="text-caption">{{ corrente }}</span>
    </div>
    <div class="text-caption text-grey q-mt-xs">
      Tocca una cartella per aprirla · «Seleziona» per scegliere file <em>o</em> cartella come evidenza.
    </div>
    <q-banner v-if="errore" class="bg-negative text-white q-mt-sm" data-testid="errore">{{ errore }}</q-banner>
    <q-list separator>
      <q-item
        v-for="v in voci"
        :key="v.path"
        clickable
        data-testid="voce"
        :active="v.path === props.selezionato"
        active-class="bg-primary text-white"
        @click="clic(v)"
      >
        <q-item-section avatar><q-icon :name="icona(v)" /></q-item-section>
        <q-item-section data-testid="nome">{{ v.name }}</q-item-section>
        <q-item-section side data-testid="dimensione">{{ dimensione(v.size) }}</q-item-section>
        <q-item-section side>
          <q-btn
            dense
            flat
            color="primary"
            icon="check"
            label="Seleziona"
            data-testid="seleziona"
            @click.stop="scegli(v)"
          />
        </q-item-section>
      </q-item>
    </q-list>
  </div>
</template>
