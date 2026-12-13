import { globalShortcut } from 'electron'

export interface ShortcutActions {
  kill(): void
  resume(): void
  togglePanel(): void
}

// Push-to-talk (hold Shift+Win) is not registered here: Electron's globalShortcut
// only reports key-down for a full accelerator, with no key-up and no
// modifier-only combos. The engine's low-level keyboard hook detects the hold.
export function registerShortcuts(actions: ShortcutActions): void {
  const bindings: [string, () => void][] = [
    ['Control+Alt+Shift+Backspace', actions.kill],
    ['Control+Alt+Enter', actions.resume],
    ['Control+Alt+Space', actions.togglePanel]
  ]
  for (const [accel, fn] of bindings) {
    const ok = globalShortcut.register(accel, fn)
    if (!ok) console.warn(`[shell] could not register global shortcut ${accel} (taken by another app?)`)
  }
}

export function unregisterShortcuts(): void {
  globalShortcut.unregisterAll()
}
