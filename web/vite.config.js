import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// 開發時 npm run dev（:5173）把 API 轉給 api.py（:8000）；正式使用 npm run build 後由 api.py 直接提供 dist/
export default defineConfig({
  plugins: [vue()],
  server: {
    host: '127.0.0.1',
    proxy: { '/api': 'http://127.0.0.1:8000', '/ws': { target: 'ws://127.0.0.1:8000', ws: true } },
  },
})
