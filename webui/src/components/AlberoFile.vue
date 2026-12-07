<script setup>
// Albero dei file (presentazione): costruisce un albero dai percorsi dei FileInfo gia
// caricati (evidenza > cartelle > file). Non fa fetch: il caricamento (bounded) e' del
// chiamante. Affordance D2: icone per categoria, colore utile/scartabile, badge
// cancellato/cifrato, conteggio file per cartella.
import { computed, ref, watch } from 'vue'

const props = defineProps({
  files: { type: Array, default: () => [] }, // [FileInfo]
  espandiTutto: { type: Boolean, default: false }, // default: solo le evidenze aperte
})

const ICONE = {
  immagine: 'image', video: 'movie', audio: 'audiotrack', documento: 'description',
  email: 'mail', messaggio: 'chat', database: 'storage', archivio: 'inventory_2',
  registro: 'settings', browser: 'public', eseguibile: 'terminal', testo: 'article',
}
const iconaFile = (categoria) => ICONE[(categoria || '').toLowerCase()] || 'insert_drive_file'
const classeUtilita = (u) =>
  u === 'utile' ? 'text-positive' : u === 'scartabile' ? 'text-grey' : ''

const nodi = computed(() => {
  const evidenze = new Map()
  for (const file of props.files) {
    const ev = file.evidenza_id || 'evidenza'
    if (!evidenze.has(ev)) {
      evidenze.set(ev, { label: ev, nodeKey: 'ev:' + ev, icon: 'storage', dir: true, count: 0, children: [], mappa: new Map() })
    }
    const radice = evidenze.get(ev)
    const parti = (file.percorso || file.id).split('/').filter(Boolean)
    const ultimo = parti.length - 1
    // Il BE usa tipo = file | cartella | link: cartelle e link NON sono foglie-file
    // e non entrano nei conteggi "file per cartella".
    const eDir = file.tipo === 'cartella' || file.tipo === 'link'
    let cur = radice
    if (!eDir) cur.count++
    parti.forEach((nome, i) => {
      const foglia = i === ultimo && !eDir
      if (foglia) {
        cur.children.push({
          label: nome, nodeKey: 'f:' + file.id, id: file.id, icon: iconaFile(file.categoria),
          classe: classeUtilita(file.utilita), cancellato: !!file.cancellato, cifrato: !!file.cifrato,
        })
        return
      }
      let sub = cur.mappa.get(nome)
      if (!sub) {
        sub = { label: nome, nodeKey: `d:${ev}:${parti.slice(0, i + 1).join('/')}`, icon: 'folder', dir: true, count: 0, children: [], mappa: new Map() }
        cur.mappa.set(nome, sub)
        cur.children.push(sub)
      }
      if (!eDir) sub.count++
      cur = sub
    })
  }
  return [...evidenze.values()]
})

// Espansione client-side: le radici (evidenze) si aprono da sole man mano che compaiono.
const aperti = ref([])
watch(nodi, (n) => {
  for (const r of n) if (!aperti.value.includes(r.nodeKey)) aperti.value = [...aperti.value, r.nodeKey]
}, { immediate: true })
</script>

<template>
  <q-tree
    v-if="nodi.length"
    :nodes="nodi"
    node-key="nodeKey"
    no-connectors
    :default-expand-all="espandiTutto"
    v-model:expanded="aperti"
    data-testid="albero"
  >
    <template #default-header="{ node }">
      <div class="row items-center no-wrap" :class="node.classe" :data-testid="node.id ? 'nodo-' + node.id : undefined">
        <q-icon :name="node.icon" class="q-mr-sm" />
        <span>{{ node.label }}</span>
        <q-badge v-if="node.dir" color="grey-6" class="q-ml-sm" data-testid="conteggio">{{ node.count }}</q-badge>
        <span v-if="node.cancellato" class="q-ml-sm" data-testid="badge-cancellato">🗑️</span>
        <span v-if="node.cifrato" class="q-ml-sm" data-testid="badge-cifrato">🔒</span>
      </div>
    </template>
  </q-tree>
  <div v-else class="text-grey text-caption" data-testid="albero-vuoto">Nessun file ancora.</div>
</template>
