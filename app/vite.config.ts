import { defineConfig } from 'vite';

export default defineConfig({
  root: 'ui',
  clearScreen: false,
  server: { port: 1420, strictPort: true },
  // safari16 covers the WebKit that Tauri uses on macOS and older Linux distros.
  build: { outDir: '../dist', emptyOutDir: true, target: 'safari16' },
});
