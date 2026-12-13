import { existsSync } from 'node:fs'
import { join } from 'node:path'
import { homedir } from 'node:os'
import { screen } from 'electron'
import type { EngineLaunch, ShellPlatform } from './index'

// Placeholder for non-Windows platforms. macOS reports engine coordinates in
// points already, so a real port may only need the identity transform; this
// version approximates with the primary display's scale factor.
export function createGenericPlatform(): ShellPlatform {
  const scale = (): number => screen.getPrimaryDisplay().scaleFactor || 1
  return {
    physicalToDip(x, y) {
      const s = scale()
      return { x: x / s, y: y / s }
    },
    dipToPhysical(x, y) {
      const s = scale()
      return { x: Math.round(x * s), y: Math.round(y * s) }
    },
    killProcessTree(pid) {
      try {
        process.kill(pid, 'SIGTERM')
      } catch {
        // already gone
      }
    },
    engineLaunch({ packaged, repoRoot, resourcesPath }): EngineLaunch {
      if (!packaged) {
        const engineDir = join(repoRoot, 'engine')
        return { command: 'uv', args: ['run', '--project', engineDir, 'jarvis-engine'], cwd: engineDir, env: {}, firstRun: false }
      }
      const engineDir = join(resourcesPath, 'engine')
      const base = join(process.env.XDG_DATA_HOME || join(homedir(), '.local', 'share'), 'Jarvis')
      const venv = join(base, 'engine-venv')
      return {
        command: join(resourcesPath, 'uv'),
        args: ['run', '--frozen', '--no-dev', '--project', engineDir, 'jarvis-engine'],
        cwd: engineDir,
        env: {
          UV_PROJECT_ENVIRONMENT: venv,
          UV_PYTHON_INSTALL_DIR: join(base, 'python'),
          UV_CACHE_DIR: join(base, 'uv-cache'),
          JARVIS_MODELS: join(base, 'models'),
          // Keep bytecode out of the install directory.
          PYTHONPYCACHEPREFIX: join(base, 'pycache')
        },
        firstRun: !existsSync(join(venv, 'pyvenv.cfg'))
      }
    },
    defaultRuntimeFile() {
      const base =
        process.platform === 'darwin'
          ? join(homedir(), 'Library', 'Application Support')
          : process.env.XDG_CONFIG_HOME || join(homedir(), '.config')
      return join(base, 'Jarvis', 'runtime.json')
    }
  }
}
