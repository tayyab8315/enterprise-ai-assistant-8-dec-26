import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Development only. Production reverse proxy must serve the API on the same origin.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        rewrite: path => path.replace(/^\/api/, ''),
      },
    },
  },
})
