const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("qstudioDesktop", {
  status: () => ipcRenderer.invoke("usage:status"),
  consent: enabled => ipcRenderer.invoke("usage:consent", enabled),
  reset: () => ipcRenderer.invoke("usage:reset"),
  copilot: Object.fromEntries(["status", "select", "remove", "chat", "cancel", "cancelInstall", "install", "import"]
    .map(method => [method, value => ipcRenderer.invoke(`model:${method}`, value)])),
  openData: () => ipcRenderer.invoke("desktop:open-data"),
});
