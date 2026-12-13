import { globalShortcut } from 'electron'

export interface ShortcutActions {
  kill(): void
  resume(): void
  togglePanel(): void
}

// TODO(Phase 7): push-to-talk on Shift+Win. Electron's globalShortcut only
// reports key-down for a full accelerator (no key-up, no modifier-only combos),
// so hold-to-talk needs a low-level keyboard hook. The engine already runs a
// WH_KEYBOARD_LL hook for takeover; the cleanest option is for the engine to
// detect Shift+Win down/up there and emit `ptt` events to the shell.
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
