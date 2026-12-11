import { defineConfig } from 'vite'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig({
  plugins: [tailwindcss()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: {
      '/api/': {
        target: process.env.VERICLAIM_API_URL || 'http://127.0.0.1:8000',
        rewrite: (path) => path.slice(4),
      },
    },
    fs: { strict: true, allow: ['.'] },
  },
})
