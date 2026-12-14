/// <reference types="vite/client" />

export interface DesktopBridge {
  isElectron: boolean;
  getSettings: () => Promise<{ serverUrl: string; operator: string }>;
  saveSettings: (settings: { serverUrl: string; operator: string }) => Promise<{ serverUrl: string; operator: string }>;
  getAppVersion: () => Promise<string>;
  openExternal: (url: string) => Promise<void>;
  showItemInFolder: (filePath: string) => Promise<void>;
  saveFile: (defaultName: string, bytes: Uint8Array) => Promise<{ saved: boolean; filePath?: string }>;
}

declare global {
  interface Window {
    mhiDesktop?: DesktopBridge;
  }
}

export {};
