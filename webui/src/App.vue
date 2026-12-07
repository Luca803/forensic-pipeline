<script setup>
// Guscio dell'app: barra di navigazione (Casi / caso corrente / Esci) e intercetta
// l'evento `avvia` emesso da ApriConfig (passaggio configurazione -> esecuzione).
import { computed } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { useCasoStore } from './stores/caso.js'
import { useJobStore } from './stores/job.js'
import { useAuthStore } from './stores/auth.js'

const router = useRouter()
const route = useRoute()
const caso = useCasoStore()
const job = useJobStore()
const auth = useAuthStore()

// L'header non compare sulla schermata di login.
const mostraHeader = computed(() => !!route.name && route.name !== 'login')
const nomeCaso = computed(() => caso.corrente?.name || '')

function vaiCasi() {
  router.push({ name: 'casi' })
}
function vaiRiepilogo() {
  router.push({ name: 'riepilogo' })
}
function vaiRisultati() {
  router.push({ name: 'risultati' })
}
function esci() {
  auth.logout()
  router.push({ name: 'login' })
}

async function onAvvia({ input_path, config }) {
  // Il caso può essere stato perso da un reload: prova a ripristinarlo.
  const corrente = await caso.assicuraCorrente()
  if (!corrente) { await router.push({ name: 'casi' }); return }
  await job.avvia(corrente.case_id, { input_path, config })
  await router.push({ name: 'esecuzione' })
}
</script>

<template>
  <q-layout view="hHh lpR fFf">
    <q-header v-if="mostraHeader" elevated>
      <q-toolbar>
        <q-btn flat dense icon="folder" label="Casi" data-testid="nav-casi" @click="vaiCasi" />
        <q-toolbar-title class="text-subtitle1">Analisi forense</q-toolbar-title>
        <q-chip v-if="nomeCaso" dense icon="badge" :label="nomeCaso" data-testid="nav-caso" />
        <q-btn v-if="caso.corrente" flat dense icon="table_view" label="Risultati" data-testid="nav-risultati" @click="vaiRisultati" />
        <q-btn v-if="caso.corrente" flat dense icon="dashboard" label="Riepilogo" data-testid="nav-riepilogo" @click="vaiRiepilogo" />
        <q-btn flat dense icon="logout" label="Esci" data-testid="nav-logout" @click="esci" />
      </q-toolbar>
    </q-header>
    <q-page-container>
      <router-view v-slot="{ Component }">
        <component :is="Component" @avvia="onAvvia" />
      </router-view>
    </q-page-container>
  </q-layout>
</template>
