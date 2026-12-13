/// <reference types="vite/client" />
import type { OverlayApi, PanelApi } from '../shared/ipc'

declare global {
  interface Window {
    jarvisOverlay: OverlayApi
    jarvis: PanelApi
  }
}

export {}
