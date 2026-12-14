import { contextBridge, ipcRenderer } from "electron";

export interface DesktopSettings {
  serverUrl: string;
  operator: string;
}

contextBridge.exposeInMainWorld("mhiDesktop", {
  isElectron: true,
  getSettings: (): Promise<DesktopSettings> => ipcRenderer.invoke("desktop:getSettings"),
  saveSettings: (settings: DesktopSettings): Promise<DesktopSettings> =>
    ipcRenderer.invoke("desktop:saveSettings", settings),
  getAppVersion: (): Promise<string> => ipcRenderer.invoke("desktop:getAppVersion"),
  openExternal: (url: string): Promise<void> => ipcRenderer.invoke("desktop:openExternal", url),
  showItemInFolder: (filePath: string): Promise<void> =>
    ipcRenderer.invoke("desktop:showItemInFolder", filePath),
  saveFile: (
    defaultName: string,
    bytes: Uint8Array,
  ): Promise<{ saved: boolean; filePath?: string }> =>
    ipcRenderer.invoke("desktop:saveFile", { defaultName, bytes }),
});
