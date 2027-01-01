import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// 開發時 npm run dev（:5173）把 API 轉給 api.py（:8000）；正式使用 npm run build 後由 api.py 直接提供 dist/
// npm run dev:fake 改接 fake_ui.py（:8001），改版面時不會動到正式收集
export default defineConfig(({ mode }) => {
  const api = `127.0.0.1:${mode === 'fake' ? 8001 : 8000}`
  return {
    plugins: [vue()],
    server: {
      host: '127.0.0.1',
      proxy: { '/api': `http://${api}`, '/ws': { target: `ws://${api}`, ws: true } },
    },
  }
})
