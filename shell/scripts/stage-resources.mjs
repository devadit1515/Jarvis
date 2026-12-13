#!/usr/bin/env node
// Stages the files electron-builder bundles as extraResources into shell/dist/stage/:
//   engine/   the engine source (pyproject.toml, uv.lock, .python-version, jarvis/), without
//             .venv, tests, evals or bytecode caches
//   uv.exe    copied from JARVIS_UV_EXE, or from the uv found on PATH (never downloaded)
//   licenses/ third-party notices from the repo's third_party/ folder

import { execFileSync } from 'node:child_process'
import { cpSync, existsSync, mkdirSync, readdirSync, rmSync, statSync } from 'node:fs'
import { basename, dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const shell = join(dirname(fileURLToPath(import.meta.url)), '..')
const repo = join(shell, '..')
const engine = join(repo, 'engine')
const stage = join(shell, 'dist', 'stage')

function fail(msg) {
  console.error(`stage-resources: ${msg}`)
  process.exit(1)
}

function findUv() {
  const fromEnv = process.env.JARVIS_UV_EXE
  if (fromEnv) {
    if (!existsSync(fromEnv)) fail(`JARVIS_UV_EXE points to a missing file: ${fromEnv}`)
    return fromEnv
  }
  try {
    const out = execFileSync(process.platform === 'win32' ? 'where' : 'which', ['uv'], { encoding: 'utf8' })
    const first = out
      .split(/\r?\n/)
      .map((l) => l.trim())
      .find((l) => l && existsSync(l))
    if (first) return first
  } catch {
    // fall through
  }
  fail('uv not found. Install uv or set JARVIS_UV_EXE to the path of uv.exe.')
}

const SKIP_DIRS = new Set(['__pycache__', '.venv', 'tests', 'evals', '.pytest_cache', '.ruff_cache'])

function copyEngine() {
  const dest = join(stage, 'engine')
  mkdirSync(dest, { recursive: true })
  for (const f of ['pyproject.toml', 'uv.lock', '.python-version']) {
    const src = join(engine, f)
    if (!existsSync(src)) fail(`missing ${src}`)
    cpSync(src, join(dest, f))
  }
  cpSync(join(engine, 'jarvis'), join(dest, 'jarvis'), {
    recursive: true,
    filter: (src) => {
      const name = basename(src)
      if (statSync(src).isDirectory()) return !SKIP_DIRS.has(name)
      return !name.endsWith('.pyc') && !name.endsWith('.pyo')
    }
  })
}

function countFiles(dir) {
  let n = 0
  for (const e of readdirSync(dir, { withFileTypes: true })) n += e.isDirectory() ? countFiles(join(dir, e.name)) : 1
  return n
}

rmSync(stage, { recursive: true, force: true })
mkdirSync(stage, { recursive: true })
copyEngine()
const uv = findUv()
cpSync(uv, join(stage, process.platform === 'win32' ? 'uv.exe' : 'uv'))
const licenses = join(repo, 'third_party')
if (existsSync(licenses)) cpSync(licenses, join(stage, 'licenses'), { recursive: true })

console.log(`stage-resources: engine (${countFiles(join(stage, 'engine'))} files), uv from ${uv}, into ${stage}`)
