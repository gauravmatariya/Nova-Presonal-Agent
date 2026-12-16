import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { rendererAssets } from './scripts/renderer-assets.mjs'

// https://vite.dev/config/
export default defineConfig({
  base: './',
  plugins: [react(), rendererAssets()],
  build: {copyPublicDir: false},
  server: {
    watch: {
      ignored: ['**/public/**', '**/*.mp4', '**/*.mp3', '**/*.wav'],
    },
  },
})
