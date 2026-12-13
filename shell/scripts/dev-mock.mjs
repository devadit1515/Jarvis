#!/usr/bin/env node
// Start the shell attached to the mock engine (run `npm run mock-engine` first).
// Pass --preview to run the production build instead of the dev server.
// Extra env (e.g. JARVIS_NO_CONTENT_PROTECTION=1) is passed through.

import { spawn } from 'node:child_process'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = join(dirname(fileURLToPath(import.meta.url)), '..')
const preview = process.argv.includes('--preview')
const env = {
  ...process.env,
  JARVIS_ATTACH: '1',
  JARVIS_RUNTIME_FILE: process.env.JARVIS_RUNTIME_FILE || join(tmpdir(), 'jarvis-mock', 'runtime.json')
}

const child = spawn(process.execPath, [join(root, 'node_modules', 'electron-vite', 'bin', 'electron-vite.js'), preview ? 'preview' : 'dev'], {
  cwd: root,
  env,
  stdio: 'inherit'
})
child.on('exit', (code) => process.exit(code ?? 0))
for (const sig of ['SIGINT', 'SIGTERM']) process.on(sig, () => child.kill(sig))
