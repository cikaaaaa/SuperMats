import { defineConfig } from 'vite';

// HtmlDialog loads the UI from disk (file://). Chromium blocks ES module
// scripts on file://, so the bundle is built as a classic IIFE script and
// the module attributes are removed from the generated HTML.
const classicScripts = () => ({
  name: 'supermats-classic-scripts',
  enforce: 'post',
  transformIndexHtml(html) {
    return html
      .replace(/<script type="module" crossorigin/g, '<script defer')
      .replace(/<link rel="stylesheet" crossorigin/g, '<link rel="stylesheet"');
  },
});

export default defineConfig({
  base: './',
  plugins: [classicScripts()],
  build: {
    outDir: '../extension/supermats/html',
    emptyOutDir: true,
    target: 'chrome110', // SketchUp 2024+ ships a recent Chromium (CEF)
    modulePreload: false,
    sourcemap: false,
    // three.js (3D PBR preview) makes the bundle ~600 KB; it loads from disk.
    chunkSizeWarningLimit: 900,
    rollupOptions: {
      output: { format: 'iife', inlineDynamicImports: true },
    },
  },
});
