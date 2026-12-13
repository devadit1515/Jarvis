// The overlay ignores the mouse except over interactive elements (cards, the
// timeline header). With setIgnoreMouseEvents(true, {forward: true}) Chromium
// still receives mouse moves, so mouseenter fires and we ask main to start
// accepting clicks; mouseleave hands the mouse back to the desktop.

const hovered = new Set<Element>()
let current = false

function sync(): void {
  const on = hovered.size > 0
  if (on === current) return
  current = on
  window.jarvisOverlay.setInteractive(on)
}

export interface InteractiveOptions {
  /**
   * Hover this long before the element takes the mouse. Elements that sit over
   * other apps' controls (the timeline over title-bar buttons) use a dwell so
   * a quick click still reaches the app underneath.
   */
  dwellMs?: number
}

export function makeInteractive(el: HTMLElement, opts: InteractiveOptions = {}): void {
  let timer = 0
  el.addEventListener('mouseenter', () => {
    if (opts.dwellMs) {
      window.clearTimeout(timer)
      timer = window.setTimeout(() => {
        hovered.add(el)
        el.classList.add('is-armed')
        sync()
      }, opts.dwellMs)
      return
    }
    hovered.add(el)
    sync()
  })
  el.addEventListener('mouseleave', () => {
    window.clearTimeout(timer)
    el.classList.remove('is-armed')
    hovered.delete(el)
    sync()
  })
}

/** Call when an interactive element is removed (mouseleave will not fire). */
export function forgetInteractive(el: Element): void {
  hovered.delete(el)
  for (const h of [...hovered]) if (!h.isConnected) hovered.delete(h)
  sync()
}
