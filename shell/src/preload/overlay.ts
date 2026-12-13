import { contextBridge, ipcRenderer } from 'electron'
import { Channels, type OverlayApi, type OverlayMessage } from '../shared/ipc'

let subscribed = false

const api: OverlayApi = {
  ready: () => ipcRenderer.send(Channels.overlayReady),
  onMessage: (cb) => {
    if (subscribed) return
    subscribed = true
    ipcRenderer.on(Channels.overlayMessage, (_e, msg: OverlayMessage) => cb(msg))
  },
  setInteractive: (on) => ipcRenderer.send(Channels.overlayInteractive, on === true),
  setFocus: (on) => ipcRenderer.send(Channels.overlayFocus, on === true),
  answer: (requestId, answer) => ipcRenderer.invoke(Channels.overlayAnswer, String(requestId), String(answer)),
  replay: (requestId) => ipcRenderer.invoke(Channels.overlayReplay, String(requestId))
}

contextBridge.exposeInMainWorld('jarvisOverlay', api)
