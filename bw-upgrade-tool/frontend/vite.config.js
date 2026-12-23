import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// `npm run dev` serves the screens and passes /api to the Python backend.
export default defineConfig({
  plugins: [react()],
  server: { proxy: { '/api': { target: 'http://127.0.0.1:8610', changeOrigin: true } } },
})
