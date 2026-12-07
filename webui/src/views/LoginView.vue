<template>
  <div class="flex flex-center" style="min-height: 100vh">
    <q-form class="q-gutter-md" style="width: 22rem" @submit.prevent="invia">
      <div class="text-h6">Accesso</div>
      <q-input
        v-model="chiave"
        type="password"
        label="Chiave API"
        outlined
        autofocus
        :error="!!errore"
        :error-message="errore"
      />
      <q-btn type="submit" label="Entra" color="primary" :loading="inCorso" :disable="!chiave" />
    </q-form>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { client } from '../api/client.js'
import { useAuthStore } from '../stores/auth.js'

const router = useRouter()
const auth = useAuthStore()
const chiave = ref('')
const errore = ref('')
const inCorso = ref(false)

async function invia() {
  errore.value = ''
  inCorso.value = true
  try {
    await client.health(chiave.value)
    auth.setKey(chiave.value)
    await router.push('/casi')
  } catch (e) {
    errore.value =
      e?.response?.status === 401 ? 'Chiave non valida' : 'Server non raggiungibile'
  } finally {
    inCorso.value = false
  }
}
</script>
