// Every OS-specific call in the main process goes through this module, so a
// macOS implementation can be added without touching the rest of main.

import type { DipPoint } from '../../shared/ipc'
import { createGenericPlatform } from './generic'
import { createWindowsPlatform } from './windows'

export interface ShellPlatform {
  /** Physical virtual-desktop pixels (engine space) to Electron DIP. */
  physicalToDip(x: number, y: number): DipPoint
  /** Electron DIP to physical virtual-desktop pixels (engine space). */
  dipToPhysical(x: number, y: number): DipPoint
  /** Kill a process and all of its children. */
  killProcessTree(pid: number): void
  /** Default location of the engine's runtime.json. */
  defaultRuntimeFile(): string
}

let instance: ShellPlatform | null = null

export function platform(): ShellPlatform {
  if (!instance) instance = process.platform === 'win32' ? createWindowsPlatform() : createGenericPlatform()
  return instance
}
