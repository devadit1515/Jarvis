import { spawnSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import { join } from 'node:path'
import { homedir } from 'node:os'
import { screen } from 'electron'
import type { EngineLaunch, ShellPlatform } from './index'

export function createWindowsPlatform(): ShellPlatform {
  return {
    physicalToDip(x, y) {
      // screenToDipPoint picks the display that contains the physical point and
      // applies that display's scale factor, so mixed-DPI setups map correctly.
      return screen.screenToDipPoint({ x: Math.round(x), y: Math.round(y) })
    },
    dipToPhysical(x, y) {
      return screen.dipToScreenPoint({ x: Math.round(x), y: Math.round(y) })
    },
    killProcessTree(pid) {
      // `uv run` starts python as a child; killing only uv would orphan it.
      spawnSync('taskkill', ['/pid', String(pid), '/T', '/F'], { windowsHide: true, stdio: 'ignore' })
    },
    engineLaunch({ packaged, repoRoot, resourcesPath }): EngineLaunch {
      if (!packaged) {
        const engineDir = join(repoRoot, 'engine')
        return { command: 'uv', args: ['run', '--project', engineDir, 'jarvis-engine'], cwd: engineDir, env: {}, firstRun: false }
      }
      // Installed app: bundled uv.exe runs the bundled engine source against a
      // per-user environment, so the install directory stays read-only in practice.
      const engineDir = join(resourcesPath, 'engine')
      const base = join(process.env.LOCALAPPDATA || join(homedir(), 'AppData', 'Local'), 'Jarvis')
      const venv = join(base, 'engine-venv')
      return {
        command: join(resourcesPath, 'uv.exe'),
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
      const appData = process.env.APPDATA || join(homedir(), 'AppData', 'Roaming')
      return join(appData, 'Jarvis', 'runtime.json')
    }
  }
}
