import { resolve } from 'node:path'
import { defineConfig } from 'electron-vite'
import type { Plugin } from 'vite'

// Strict CSP for every renderer page. The dev server needs inline styles (Vite
// injects CSS through <style> tags) and its HMR websocket; production builds get
// neither. No remote origins are ever allowed.
function cspPlugin(command: 'build' | 'serve'): Plugin {
  const dev = command === 'serve'
  const policy = [
    "default-src 'none'",
    "script-src 'self'",
    dev ? "style-src 'self' 'unsafe-inline'" : "style-src 'self'",
    "img-src 'self' data:",
    "font-src 'self'",
    dev ? "connect-src 'self' ws://localhost:* http://localhost:*" : "connect-src 'self'",
    "media-src 'self'",
    "base-uri 'none'",
    "form-action 'none'",
    "object-src 'none'"
  ].join('; ')
  return {
    name: 'jarvis-csp',
    transformIndexHtml(html) {
      return html.replace('%JARVIS_CSP%', policy)
    }
  }
}

export default defineConfig(({ command }) => ({
  main: {
    build: {
      rolldownOptions: {
        input: { index: resolve(__dirname, 'src/main/index.ts') }
      }
    }
  },
  preload: {
    build: {
      // Sandboxed preloads cannot require sibling chunks, so each one is a
      // standalone bundle.
      isolatedEntries: true,
      externalizeDeps: false,
      rolldownOptions: {
        input: {
          overlay: resolve(__dirname, 'src/preload/overlay.ts'),
          panel: resolve(__dirname, 'src/preload/panel.ts'),
          audio: resolve(__dirname, 'src/preload/audio.ts'),
          setup: resolve(__dirname, 'src/preload/setup.ts')
        }
      }
    }
  },
  renderer: {
    root: resolve(__dirname, 'src/renderer'),
    plugins: [cspPlugin(command)],
    // The mic capture AudioWorklet is loaded with `?worker&url`; worklets are module scripts.
    worker: { format: 'es' },
    build: {
      rolldownOptions: {
        input: {
          overlay: resolve(__dirname, 'src/renderer/overlay/index.html'),
          panel: resolve(__dirname, 'src/renderer/panel/index.html'),
          audio: resolve(__dirname, 'src/renderer/audio/index.html'),
          setup: resolve(__dirname, 'src/renderer/setup/index.html')
        }
      }
    }
  }
}))
