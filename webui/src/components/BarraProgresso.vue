<script setup>
// Barra di avanzamento "muta": riceve una frazione 0..1 e un'etichetta, nessuna logica.
defineProps({
  value: { type: Number, default: 0 },
  label: { type: String, default: '' },
})
</script>

<template>
  <div class="q-my-sm">
    <div v-if="label" class="row justify-between text-caption q-mb-xs">
      <span>{{ label }}</span>
      <span>{{ Math.round(value * 100) }}%</span>
    </div>
    <q-linear-progress :value="value" size="18px" rounded color="primary" track-color="grey-3" />
  </div>
</template>
