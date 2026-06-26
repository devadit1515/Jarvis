// Bridge between the HUD renderer and the Electron main process.
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('jarvis', {
  // actions the HUD can trigger
  speak:   (text)    => ipcRenderer.send('speak', text),
  openApp: (name)    => ipcRenderer.send('open-app', name),
  media:   (action)  => ipcRenderer.send('media', action),
  build:   (request) => ipcRenderer.send('build', request),
  chat:    (text)    => ipcRenderer.send('chat', text),
  setMode: (mode)    => ipcRenderer.send('set-mode', mode),
  quit:    ()        => ipcRenderer.send('quit'),

  // events from main
  onHeard:        (cb) => ipcRenderer.on('heard', (e, text) => cb(text)),
  onMode:         (cb) => ipcRenderer.on('mode', (e, mode) => cb(mode)),
  onBuildStarted: (cb) => ipcRenderer.on('build-started', (e, slug) => cb(slug)),
  onLevel:        (cb) => ipcRenderer.on('level', (e, lvl) => cb(lvl)),
  onSpeakAudio:   (cb) => ipcRenderer.on('speak-audio', (e, b64) => cb(b64)),
  onReply:        (cb) => ipcRenderer.on('reply', (e, text) => cb(text)),
});
