import { fileURLToPath, URL } from 'node:url'
import { version as viteVersion } from 'vite'
import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

const vendorGroups = [
  { name: 'react-core', test: /[/\\]node_modules[/\\](react|react-dom|scheduler)[/\\]/ },
  { name: 'router', test: /[/\\]node_modules[/\\](react-router(-dom)?|@remix-run[/\\]router)[/\\]/ },
  { name: 'query', test: /[/\\]node_modules[/\\]@tanstack[/\\](query-core|react-query)[/\\]/ },
  { name: 'icons', test: /[/\\]node_modules[/\\]lucide-react[/\\]/ },
]

function manualChunks(id) {
  return vendorGroups.find(({ test }) => test.test(id))?.name
}

export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: Number.parseInt(viteVersion, 10) >= 8
    ? { rolldownOptions: { output: { codeSplitting: { groups: vendorGroups } } } }
    : { rollupOptions: { output: { manualChunks } } },
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    host: '0.0.0.0',
    port: 5173,
  },
  test: {
    globals: true,
    maxWorkers: 4,
    setupFiles: ['./tests/setup.js'],
  },
})
