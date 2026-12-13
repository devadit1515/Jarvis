import { contextBridge, ipcRenderer } from 'electron'
import { Channels, type PanelApi, type PanelMessage } from '../shared/ipc'

let subscribed = false

const api: PanelApi = {
  onMessage: (cb) => {
    if (subscribed) return
    subscribed = true
    ipcRenderer.on(Channels.panelMessage, (_e, msg: PanelMessage) => cb(msg))
  },
  status: () => ipcRenderer.invoke(Channels.panelStatus),
  history: () => ipcRenderer.invoke(Channels.panelHistory),
  submit: (text) => ipcRenderer.invoke(Channels.panelSubmit, String(text)),
  getSettings: () => ipcRenderer.invoke(Channels.panelSettingsGet),
  setSettings: (patch) => ipcRenderer.invoke(Channels.panelSettingsSet, patch),
  control: (action) => ipcRenderer.invoke(Channels.panelControl, action),
  cursorTest: () => ipcRenderer.invoke(Channels.panelCursorTest),
  audioStatus: () => ipcRenderer.invoke(Channels.panelAudioStatus),
  memoryList: () => ipcRenderer.invoke(Channels.panelMemoryList),
  memoryForget: (key) => ipcRenderer.invoke(Channels.panelMemoryForget, String(key)),
  loginItem: () => ipcRenderer.invoke(Channels.panelLoginItemGet),
  setLoginItem: (on) => ipcRenderer.invoke(Channels.panelLoginItemSet, on === true),
  openSetup: () => ipcRenderer.send(Channels.panelOpenSetup)
}

contextBridge.exposeInMainWorld('jarvis', api)
