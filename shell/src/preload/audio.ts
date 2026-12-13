/// <reference lib="dom" />
// The audio window's only bridge: main hands over a MessagePort, which is
// passed into the page's main world (MessagePorts can't cross contextBridge).
// All audio traffic then flows over that port; nothing else is exposed.
import { ipcRenderer } from 'electron'
import { Channels } from '../shared/ipc'

ipcRenderer.on(Channels.audioPort, (e) => {
  const [port] = e.ports
  if (port) window.postMessage({ type: 'jarvis-audio-port' }, window.location.origin === 'null' ? '*' : window.location.origin, [port])
})
