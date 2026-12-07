<script setup>
import { ref, watch, onBeforeUnmount } from 'vue'
import { client } from '../api/client.js'

// Due modalita':
//  - `voceId` (+ `mime`): byte letti ON-DEMAND dall'evidenza via readEvidenceFile
//    (record media/file; `artifacts/` e' vuota). Il tipo si deduce dal `mime`.
//  - `path`: artefatto salvato nel caso via readArtifact (retro-compatibile). Il tipo
//    si deduce dall'estensione o dal type del blob.
const props = defineProps({
  caseId: { type: String, required: true },
  path: { type: String, default: '' },
  voceId: { type: String, default: '' },
  mime: { type: String, default: '' },
})

// Riconoscimento per estensione: audio e video oltre a immagini/PDF.
const AUDIO = /\.(mp3|m4a|wav|ogg|aac|flac)$/i
const VIDEO = /\.(mp4|mov|webm|mkv|avi)$/i

const url = ref(null)
const tipo = ref('img') // 'img' | 'pdf' | 'audio' | 'video'
const errore = ref('')
const imgErrore = ref(false) // l'immagine non si e' caricata (fallback testuale)
let corrente = null
let seq = 0

function rilascia() {
  if (corrente) {
    try { URL.revokeObjectURL(corrente) } catch { /* jsdom/ambiente senza URL */ }
  }
  corrente = null
  url.value = null
}

// Deduce il tipo di anteprima da mime (modalita' voceId) o estensione/blob (modalita' path).
function deduciTipo(blob) {
  const mime = props.mime || blob?.type || ''
  const path = props.path || ''
  if (mime === 'application/pdf' || /\.pdf$/i.test(path)) return 'pdf'
  if (/^audio\//.test(mime) || AUDIO.test(path)) return 'audio'
  if (/^video\//.test(mime) || VIDEO.test(path)) return 'video'
  return 'img'
}

async function carica() {
  const mio = ++seq
  rilascia()
  errore.value = ''
  imgErrore.value = false
  if (!props.voceId && !props.path) return
  try {
    const blob = props.voceId
      ? await client.readEvidenceFile(props.caseId, props.voceId)
      : await client.readArtifact(props.caseId, props.path)
    if (mio !== seq) return
    tipo.value = deduciTipo(blob)
    corrente = URL.createObjectURL(blob)
    url.value = corrente
  } catch (e) {
    if (mio === seq) errore.value = e?.message || 'Anteprima non disponibile'
  }
}

watch(() => [props.caseId, props.path, props.voceId, props.mime], carica, { immediate: true })
onBeforeUnmount(() => { seq++; rilascia() })
</script>

<template>
  <div data-testid="anteprima-media">
    <q-banner v-if="errore" class="bg-negative text-white" data-testid="anteprima-errore">{{ errore }}</q-banner>
    <iframe v-else-if="url && tipo === 'pdf'" :src="url" style="width:100%;height:60vh;border:0" data-testid="anteprima-pdf" />
    <audio v-else-if="url && tipo === 'audio'" :src="url" controls style="width:100%" data-testid="anteprima-audio" />
    <video v-else-if="url && tipo === 'video'" :src="url" controls style="max-width:100%;max-height:60vh" data-testid="anteprima-video" />
    <div v-else-if="url && imgErrore" class="text-grey text-caption" data-testid="anteprima-fallback">Anteprima non disponibile</div>
    <q-img v-else-if="url" :src="url" fit="contain" style="max-height:60vh" data-testid="anteprima-img" @error="imgErrore = true" />
    <q-spinner v-else />
  </div>
</template>
