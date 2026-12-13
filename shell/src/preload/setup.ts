import { contextBridge, ipcRenderer } from 'electron'
import { Channels, type SetupApi, type SetupMessage } from '../shared/ipc'

let subscribed = false

const api: SetupApi = {
  onMessage: (cb) => {
    if (subscribed) return
    subscribed = true
    ipcRenderer.on(Channels.setupMessage, (_e, msg: SetupMessage) => cb(msg))
  },
  state: () => ipcRenderer.invoke(Channels.setupState),
  onboarding: () => ipcRenderer.invoke(Channels.setupOnboarding),
  acceptConsent: () => ipcRenderer.invoke(Channels.setupAcceptConsent),
  setApiKey: (key) => ipcRenderer.invoke(Channels.setupSetApiKey, String(key)),
  setVoice: (patch) =>
    ipcRenderer.invoke(Channels.setupSetVoice, {
      voice: typeof patch.voice === 'boolean' ? patch.voice : undefined,
      wake_word: typeof patch.wake_word === 'boolean' ? patch.wake_word : undefined
    }),
  installVoice: () => ipcRenderer.invoke(Channels.setupInstallVoice),
  micCheck: (on) => ipcRenderer.send(Channels.setupMicCheck, on === true),
  copy: (text) => ipcRenderer.send(Channels.setupCopy, String(text)),
  close: () => ipcRenderer.send(Channels.setupClose)
}

contextBridge.exposeInMainWorld('jarvisSetup', api)
