import { spawnSync } from 'node:child_process'
import { join } from 'node:path'
import { homedir } from 'node:os'
import { screen } from 'electron'
import type { ShellPlatform } from './index'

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
    defaultRuntimeFile() {
      const appData = process.env.APPDATA || join(homedir(), 'AppData', 'Roaming')
      return join(appData, 'Jarvis', 'runtime.json')
    }
  }
}
