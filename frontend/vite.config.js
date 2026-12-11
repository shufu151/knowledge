import { fileURLToPath } from 'node:url'
import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

const projectRoot = fileURLToPath(new URL('..', import.meta.url))

export default defineConfig(({ mode }) => {
  const { KH_API_PORT = '8000' } = loadEnv(mode, projectRoot, 'KH_API_')
  return {
    plugins: [react()],
    server: { port: 5173, proxy: { '/api': 'http://127.0.0.1:' + KH_API_PORT } },
  }
})
