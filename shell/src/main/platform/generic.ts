import { join } from 'node:path'
import { homedir } from 'node:os'
import { screen } from 'electron'
import type { ShellPlatform } from './index'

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
    defaultRuntimeFile() {
      const base =
        process.platform === 'darwin'
          ? join(homedir(), 'Library', 'Application Support')
          : process.env.XDG_CONFIG_HOME || join(homedir(), '.config')
      return join(base, 'Jarvis', 'runtime.json')
    }
  }
}
