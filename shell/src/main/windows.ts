// Shared window helpers: loading renderer pages and locking down navigation.

import { app, session, type BrowserWindow } from 'electron'
import { join } from 'node:path'

export function loadRenderer(win: BrowserWindow, page: 'overlay' | 'panel' | 'audio' | 'setup'): void {
  const devUrl = process.env.ELECTRON_RENDERER_URL
  if (!app.isPackaged && devUrl) void win.loadURL(`${devUrl}/${page}/index.html`)
  else void win.loadFile(join(__dirname, `../renderer/${page}/index.html`))
}

function isAppUrl(url: string): boolean {
  const devUrl = process.env.ELECTRON_RENDERER_URL
  if (!app.isPackaged && devUrl && (url.startsWith(devUrl) || url.startsWith(devUrl.replace(/^http/, 'ws')))) return true
  return url.startsWith('file://')
}

function isAudioPage(url: string | undefined): boolean {
  return !!url && isAppUrl(url) && /\/audio\/index\.html(?:[?#].*)?$/.test(url)
}

/**
 * No remote content anywhere: deny new windows, foreign navigation, webviews and
 * permissions. The single exception is audio-only 'media' (microphone) for the
 * hidden audio window, identified by its webContents and its page URL.
 */
export function hardenSecurity(isAudioContents: (wc: Electron.WebContents | null) => boolean): void {
  session.defaultSession.setPermissionRequestHandler((wc, permission, callback, details) => {
    if (permission !== 'media' || !isAudioContents(wc) || !isAudioPage(details.requestingUrl ?? wc.getURL())) return callback(false)
    const types = (details as Electron.MediaAccessPermissionRequest).mediaTypes ?? []
    callback(types.length > 0 && types.every((t) => t === 'audio'))
  })
  session.defaultSession.setPermissionCheckHandler((wc, permission, _origin, details) => {
    if (permission !== 'media' || !isAudioContents(wc) || !isAudioPage(wc?.getURL())) return false
    return (details as { mediaType?: string }).mediaType !== 'video'
  })
  session.defaultSession.webRequest.onBeforeRequest((details, callback) => {
    const ok =
      isAppUrl(details.url) ||
      details.url.startsWith('devtools://') ||
      details.url.startsWith('data:') ||
      details.url.startsWith('blob:')
    if (!ok) console.warn(`[shell] blocked request to ${details.url}`)
    callback({ cancel: !ok })
  })
  app.on('web-contents-created', (_e, contents) => {
    contents.setWindowOpenHandler(() => ({ action: 'deny' }))
    contents.on('will-navigate', (event, url) => {
      if (!isAppUrl(url)) event.preventDefault()
    })
    contents.on('will-attach-webview', (event) => event.preventDefault())
    // Surface renderer warnings and errors in the main log (all levels with JARVIS_DEBUG=1).
    const verbose = process.env.JARVIS_DEBUG === '1'
    contents.on('console-message', (e) => {
      if (verbose || e.level === 'warning' || e.level === 'error') {
        console.log(`[renderer:${e.level}] ${e.message} (${e.sourceId.split('/').pop()}:${e.lineNumber})`)
      }
    })
  })
}


/** Window icon. The installed app uses the executable's icon (build/icon.ico via electron-builder);
 *  in development Electron would show its own logo, so point at the same artwork. */
export function appIcon(): string | undefined {
  return app.isPackaged ? undefined : join(app.getAppPath(), 'build', 'icon.png')
}
