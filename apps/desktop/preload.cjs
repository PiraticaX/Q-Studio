const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("qstudioDesktop", {
  status: () => ipcRenderer.invoke("usage:status"),
  consent: enabled => ipcRenderer.invoke("usage:consent", enabled),
  reset: () => ipcRenderer.invoke("usage:reset"),
  openData: () => ipcRenderer.invoke("desktop:open-data"),
});
