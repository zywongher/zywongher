import { defineConfig } from 'vite';

export default defineConfig({
  // Tauri 会往 window.__TAURI_INTERNALS__ 注入内容，避免 vite 的 HMR 冲突
  clearScreen: false,
  server: {
    port: 1420,
    strictPort: true,
  },
  build: {
    target: 'es2021',
  },
});
