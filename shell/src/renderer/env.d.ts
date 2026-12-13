/// <reference types="vite/client" />
import type { OverlayApi, PanelApi, SetupApi } from '../shared/ipc'

declare global {
  interface Window {
    jarvisOverlay: OverlayApi
    jarvis: PanelApi
    jarvisSetup: SetupApi
  }
}

export {}
