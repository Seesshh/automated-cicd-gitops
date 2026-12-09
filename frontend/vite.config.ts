import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// The project-root .env is shared with the backend; only VITE_* values reach
// the browser bundle.
const ENV_DIR = '..'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, ENV_DIR, '')
  const backend = env.VITE_BACKEND_URL || 'http://localhost:8000'
  return {
    envDir: ENV_DIR,
    plugins: [react(), tailwindcss()],
    server: {
      host: env.VITE_HOST || 'localhost',
      port: Number(env.VITE_PORT || 5173),
      strictPort: true,
      // Same-origin API calls in development: no CORS, and SSE streams through.
      proxy: {
        '/api': { target: backend, changeOrigin: true },
        '/healthz': { target: backend, changeOrigin: true },
      },
    },
    preview: { port: Number(env.VITE_PORT || 5173) },
    test: {
      environment: 'jsdom',
      globals: true,
      setupFiles: ['./src/test/setup.ts'],
      css: false,
      // Tests assert same-origin API paths, whatever the developer's .env says.
      env: { VITE_API_BASE_URL: '' },
      coverage: {
        provider: 'v8',
        include: ['src/**/*.{ts,tsx}'],
        exclude: ['src/test/**', 'src/main.tsx', 'src/**/*.test.{ts,tsx}', 'src/vite-env.d.ts'],
        thresholds: { lines: 70 },
      },
    },
  }
})
