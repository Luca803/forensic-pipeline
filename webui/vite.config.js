import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { quasar, transformAssetUrls } from '@quasar/vite-plugin'

export default defineConfig({
  plugins: [vue({ template: { transformAssetUrls } }), quasar()],
  server: {
    // In dev le chiamate relative /api/... raggiungono FastAPI, come farà nginx in prod
    proxy: { '/api': 'http://127.0.0.1:8000' },
  },
})
