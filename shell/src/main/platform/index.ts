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
  /** How to start the engine: `uv run` on the repo in dev, the bundled uv + engine when packaged. */
  engineLaunch(opts: EngineLaunchOptions): EngineLaunch
}

export interface EngineLaunchOptions {
  packaged: boolean
  /** Dev: the repository root (engine/ lives under it). */
  repoRoot: string
  /** Packaged: Electron's resources directory (uv executable and engine/ are bundled there). */
  resourcesPath: string
}

export interface EngineLaunch {
  command: string
  args: string[]
  cwd: string
  /** Extra environment for the engine process. */
  env: Record<string, string>
  /** Packaged and the engine environment does not exist yet: uv will download Python and dependencies. */
  firstRun: boolean
}

let instance: ShellPlatform | null = null

export function platform(): ShellPlatform {
  if (!instance) instance = process.platform === 'win32' ? createWindowsPlatform() : createGenericPlatform()
  return instance
}
