import { app, BrowserWindow, dialog, ipcMain, Menu, shell } from "electron";
import fs from "node:fs";
import path from "node:path";

interface DesktopSettings {
  serverUrl: string;
  operator: string;
}

const DEFAULT_SETTINGS: DesktopSettings = {
  serverUrl: "http://127.0.0.1:8765",
  operator: "",
};

function settingsFilePath(): string {
  return path.join(app.getPath("userData"), "mds-hi-settings.json");
}

function readSettings(): DesktopSettings {
  try {
    const raw = fs.readFileSync(settingsFilePath(), "utf-8");
    const parsed = JSON.parse(raw) as Partial<DesktopSettings>;
    return {
      serverUrl: typeof parsed.serverUrl === "string" && parsed.serverUrl.trim() ? parsed.serverUrl.trim() : DEFAULT_SETTINGS.serverUrl,
      operator: typeof parsed.operator === "string" ? parsed.operator : "",
    };
  } catch {
    return { ...DEFAULT_SETTINGS };
  }
}

function writeSettings(next: DesktopSettings): DesktopSettings {
  const clean: DesktopSettings = {
    serverUrl: (next.serverUrl || DEFAULT_SETTINGS.serverUrl).trim().replace(/\/+$/, ""),
    operator: (next.operator || "").trim(),
  };
  fs.mkdirSync(path.dirname(settingsFilePath()), { recursive: true });
  fs.writeFileSync(settingsFilePath(), JSON.stringify(clean, null, 2), "utf-8");
  return clean;
}

function createWindow(): void {
  const iconPath = path.join(__dirname, "../build/icon.png");
  const win = new BrowserWindow({
    width: 1400,
    height: 880,
    minWidth: 1120,
    minHeight: 720,
    title: "红树林监测与互花米草识别系统 (mds-HI)",
    icon: fs.existsSync(iconPath) ? iconPath : undefined,
    backgroundColor: "#F5F7F4",
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
    },
  });

  Menu.setApplicationMenu(null);

  const devUrl = process.env.VITE_DEV_SERVER_URL;
  if (devUrl) {
    void win.loadURL(devUrl);
  } else {
    const distHtml = path.join(__dirname, "../dist/index.html");
    if (fs.existsSync(distHtml)) {
      void win.loadFile(distHtml);
    } else {
      void win.loadURL("http://127.0.0.1:5173");
    }
  }
}

app.whenReady().then(() => {
  ipcMain.handle("desktop:getSettings", () => readSettings());
  ipcMain.handle("desktop:saveSettings", (_evt, payload: DesktopSettings) => writeSettings(payload));
  ipcMain.handle("desktop:getAppVersion", () => app.getVersion());
  ipcMain.handle("desktop:openExternal", (_evt, url: string) => shell.openExternal(url));
  ipcMain.handle("desktop:showItemInFolder", (_evt, filePath: string) => {
    shell.showItemInFolder(filePath);
  });
  ipcMain.handle(
    "desktop:saveFile",
    async (_evt, payload: { defaultName: string; bytes: Uint8Array }) => {
      const result = await dialog.showSaveDialog({
        title: "保存解译成果文件",
        defaultPath: payload.defaultName,
      });
      if (result.canceled || !result.filePath) {
        return { saved: false };
      }
      fs.writeFileSync(result.filePath, Buffer.from(payload.bytes));
      return { saved: true, filePath: result.filePath };
    },
  );

  createWindow();

  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow();
    }
  });
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") {
    app.quit();
  }
});
