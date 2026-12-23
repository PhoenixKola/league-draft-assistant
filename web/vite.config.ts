import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

const api = process.env.LDA_API ?? 'http://127.0.0.1:8765'

export default defineConfig({
  plugins: [react()],
  server: { proxy: { '/api': api, '/img': api } },
})
