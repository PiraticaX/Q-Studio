const { app, BrowserWindow, dialog, ipcMain, session, shell } = require("electron");
const { spawn } = require("node:child_process");
const { randomBytes } = require("node:crypto");
const { createInterface } = require("node:readline");
const { closeSync, mkdirSync, openSync } = require("node:fs");
const path = require("node:path");
const { createLocalModels } = require("./local-models.cjs");
const { createUsage } = require("./usage.cjs");
const { endpoint } = require("./usage-config.json");

app.setName("Q-Studio");
let window, child, usage, copilot, exiting = false, origin;
const folder = () => path.join(app.getPath("userData"), "research");
const token = randomBytes(32).toString("hex");

async function launch() {
  const runtime = app.isPackaged ? path.join(process.resourcesPath, "runtime") : path.join(__dirname, "runtime");
  const repo = app.isPackaged ? path.join(runtime, "repo") : path.resolve(__dirname, "../..");
  const python = !app.isPackaged && process.env.QSTUDIO_DESKTOP_PYTHON ||
    path.join(runtime, "python", process.platform === "win32" ? "python.exe" : "bin/python3");
  const env = Object.fromEntries(Object.entries(process.env).filter(([name]) =>
    /^(PATH|HOME|SYSTEMROOT|WINDIR|TMP|TEMP|TMPDIR|USERPROFILE|LOCALAPPDATA|APPDATA|LANG)$/i.test(name)));
  env.PYTHONPATH = ["apps/api", "apps/worker", "packages/quantum-core"].map(p => path.join(repo, p)).join(path.delimiter);
  env.PYTHONUTF8 = "1";
  env.PYTHONDONTWRITEBYTECODE = "1";
  env.MPLCONFIGDIR = path.join(folder(), "matplotlib");
  mkdirSync(env.MPLCONFIGDIR, {recursive: true, mode: 0o700});
  const logPath = path.join(folder(), "startup.log");
  const log = openSync(logPath, "w", 0o600);
  try {
    child = spawn(python, ["-m", "qstudio_api.desktop", folder()], {
      cwd: repo, env, stdio: ["pipe", "pipe", log], windowsHide: true,
    });
  } finally { closeSync(log); }
  const address = new Promise((resolve, reject) => {
    child.once("error", reject);
    child.once("exit", (code, signal) => reject(new Error(
      `Local runtime exited (${code ?? signal}).\nStartup log: ${logPath}`)));
    createInterface({input: child.stdout}).on("line", line => {
      try {
        const msg = JSON.parse(line);
        if (/^http:\/\/127\.0\.0\.1:[0-9]+$/.test(msg.origin)) resolve(msg.origin);
      } catch { /* database bootstrap progress */ }
    });
  });
  child.stdin.on("error", () => {});
  child.stdin.write(JSON.stringify({token}) + "\n");
  const startupTimer = setTimeout(() => child.stdin.end(), 150_000);
  try { origin = await address; } finally { clearTimeout(startupTimer); }
  const deadline = Date.now() + 45_000;
  for (;;) {
    try {
      const result = await fetch(origin + "/api/v1/auth/session", {
        headers: {"X-QStudio-Desktop": token}, signal: AbortSignal.timeout(3000),
      });
      if (result.ok && (await result.json()).user) break;
    } catch { /* socket may still be starting */ }
    if (Date.now() > deadline) throw new Error("Local workspace did not become ready.");
    await new Promise(resolve => setTimeout(resolve, 300));
  }
  if (exiting) return;
  const partition = session.fromPartition("qstudio-local");
  partition.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));
  partition.setPermissionCheckHandler(() => false);
  partition.webRequest.onBeforeSendHeaders((details, callback) => {
    if (new URL(details.url).origin !== origin) return callback({cancel: true});
    callback({requestHeaders: {...details.requestHeaders, "X-QStudio-Desktop": token}});
  });
  usage = createUsage({folder: app.getPath("userData"), endpoint, version: app.getVersion()});
  function own(event) {
    if (event.sender !== window?.webContents || event.senderFrame !== event.sender.mainFrame ||
        new URL(event.senderFrame.url).origin !== origin) throw new Error("Invalid desktop sender");
  }
  ipcMain.handle("usage:status", event => { own(event); return usage.status(); });
  ipcMain.handle("usage:consent", (event, enabled) => {
    own(event);
    if (typeof enabled !== "boolean") throw new Error("Invalid consent");
    return usage.consent(enabled);
  });
  ipcMain.handle("usage:reset", event => { own(event); return usage.consent(false); });
  ipcMain.handle("desktop:open-data", event => { own(event); return shell.openPath(folder()); });
  copilot = createLocalModels(path.join(app.getPath("userData"), "copilot-models"));
  for (const method of ["status", "select", "remove", "chat", "cancel", "cancelInstall"]) {
    ipcMain.handle(`model:${method}`, (event, arg) => { own(event); return copilot[method](arg); });
  }
  ipcMain.handle("model:install", (event, id) => { own(event); return copilot.install(id); });
  ipcMain.handle("model:import", async (event, id) => {
    own(event);
    const chosen = await dialog.showOpenDialog(window, { properties: ["openFile"], filters: [{name: "GGUF model", extensions: ["gguf"]}] });
    if (!chosen.canceled) await copilot.install(id, chosen.filePaths[0]);
  });
  window = new BrowserWindow({width: 1380, height: 920, minWidth: 820, minHeight: 580,
    title: "Q-Studio by QIRIS", backgroundColor: "#101010", show: false,
    webPreferences: {preload: path.join(__dirname, "preload.cjs"), session: partition,
      contextIsolation: true, nodeIntegration: false, sandbox: true}});
  window.webContents.on("will-navigate", (event, target) => {
    if (new URL(target).origin !== origin) event.preventDefault();
  });
  window.webContents.setWindowOpenHandler(() => ({action: "deny"}));
  partition.on("will-download", (_event, item, contents) => {
    if (contents !== window?.webContents) return item.cancel();
    item.setSaveDialogOptions({defaultPath: path.basename(item.getFilename())});
  });
  window.once("ready-to-show", () => window?.show());
  await window.loadURL(origin + "/app");
  setTimeout(() => usage.send().catch(() => {}), 2000).unref();
  // Warm an already-installed local model in the background. This removes the
  // one-time llama.cpp startup cost from the first Copilot question without
  // blocking the workspace or downloading anything automatically.
  setTimeout(() => copilot?.warm().catch(() => {}), 1000).unref();
}

if (!app.requestSingleInstanceLock()) app.quit();
else {
  app.on("second-instance", () => { if (window?.isMinimized()) window.restore(); window?.focus(); });
  app.on("window-all-closed", () => app.quit());
  app.on("before-quit", event => {
    copilot?.close();
    if (exiting || !child || child.exitCode !== null) return;
    event.preventDefault();
    exiting = true;
    usage?.close();
    child.once("exit", () => app.quit());
    child.stdin.end();
  });
  app.whenReady().then(launch).catch(error => {
    if (!exiting) {
      console.error("Q-Studio startup:", error.message);
      dialog.showErrorBox("Q-Studio could not start",
        `${error.message}\nResearch data remains in the Q-Studio application data folder. Check free disk space and the local SQLite database log.`);
    }
    app.quit();
  });
}
