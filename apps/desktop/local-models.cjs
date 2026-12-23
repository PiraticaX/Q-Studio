const { createReadStream, createWriteStream } = require("node:fs");
const fs = require("node:fs/promises");
const { createHash, randomBytes } = require("node:crypto");
const { spawn, execFile } = require("node:child_process");
const { promisify } = require("node:util");
const { pipeline } = require("node:stream/promises");
const { Readable, Transform } = require("node:stream");
const { createServer } = require("node:net");
const { join } = require("node:path");
const { totalmem } = require("node:os");
const models = require("./local-models.json");
const exec = promisify(execFile);
const release = "b13267";
const archives = {
  "darwin-arm64": ["macos-arm64.tar.gz", "8823f4d9c70b8e69e51c86d361a7050bfa9a2b04d5ea2565f43e1757c8833a47"],
  "win32-x64": ["win-cpu-x64.zip", "d1ece60cfb215e689e3e75bbfafd9e12f32a063d293e1a8b319710325bc30d01"],
};

async function lookup(root, filename) {
  for (const item of await fs.readdir(root, { withFileTypes: true })) {
    const path = join(root, item.name);
    if (item.isFile() && item.name === filename) return path;
    if (item.isDirectory()) {
      const found = await lookup(path, filename);
      if (found) return found;
    }
  }
}

function localPort() {
  return new Promise((resolve, reject) => {
    const socket = createServer();
    socket.once("error", reject);
    socket.listen(0, "127.0.0.1", () => {
      const { port } = socket.address();
      socket.close(error => error ? reject(error) : resolve(port));
    });
  });
}

function createLocalModels(folder, { memory = totalmem() } = {}) {
  const archive = archives[`${process.platform}-${process.arch}`];
  const executable = process.platform === "win32" ? "llama-server.exe" : "llama-server";
  const runtimeDir = join(folder, release);
  const modelPath = id => join(folder, `${id}.gguf`);
  const model = id => {
    if (!Object.hasOwn(models, id)) throw new Error("Unknown local model.");
    return models[id];
  };
  let selected = null, transfer = null, worker = null, request = null;
  const verified = new Map();
  async function initialize() {
    await fs.mkdir(folder, { recursive: true, mode: 0o700 });
    if (selected === null) selected = (await fs.readFile(join(folder, "selected"), "utf8").catch(() => "")) || "";
  }
  async function installed(id) {
    return (await fs.stat(modelPath(id)).catch(() => null))?.size === model(id).bytes;
  }
  const available = async () => {
    const disk = await fs.statfs(folder);
    return disk.bavail * disk.bsize;
  };
  async function status() {
    await initialize();
    return {
      selected, memory, availableBytes: await available(), supported: !!archive, runtime: release,
      transfer: transfer ? { id: transfer.id, done: transfer.done, phase: transfer.phase } : null,
      chatting: !!request,
      models: await Promise.all(Object.entries(models).map(async ([id, m]) =>
        ({ id, name: m.name, bytes: m.bytes, minRAM: m.minRAM, installed: await installed(id),
          license: m.license, quantization: m.quantization }))),
    };
  }

  async function copyVerified(input, destination, sha256, bytes, signal, progress) {
    const hash = createHash("sha256");
    let done = 0;
    await pipeline(input, new Transform({
      transform(chunk, _encoding, next) {
        done += chunk.length;
        if (done > bytes) return next(new Error("Download exceeds its expected size."));
        hash.update(chunk);
        progress?.(done);
        next(null, chunk);
      },
    }), createWriteStream(destination, { flags: "wx", mode: 0o600 }), { signal });
    if (hash.digest("hex") !== sha256) throw new Error("File checksum did not match the pinned release.");
    if (progress && done !== bytes) throw new Error("Model file is incomplete.");
  }

  async function networkFile(url, signal) {
    const response = await fetch(url, { signal });
    if (!response.ok || !response.body) throw new Error(`Download failed (HTTP ${response.status}).`);
    return Readable.fromWeb(response.body);
  }

  async function ensureRuntime(signal) {
    const existing = await lookup(runtimeDir, executable).catch(() => null);
    if (existing) return;
    if (!archive) throw new Error("This platform does not have a bundled runtime option.");
    const [suffix, digest] = archive;
    const name = `llama-${release}-bin-${suffix}`;
    const temp = await fs.mkdtemp(join(folder, "runtime-"));
    const packed = join(temp, name);
    const unpacked = join(temp, "unpacked");
    try {
      await copyVerified(await networkFile(`https://github.com/ggml-org/llama.cpp/releases/download/${release}/${name}`, signal),
        packed, digest, 150_000_000, signal);
      await fs.mkdir(unpacked);
      await exec("tar", ["-xf", packed, "-C", unpacked], { signal, windowsHide: true });
      if (!await lookup(unpacked, executable)) throw new Error("Verified runtime archive has no inference server.");
      await fs.rename(unpacked, runtimeDir);
    } finally {
      await fs.rm(temp, { recursive: true, force: true });
    }
  }

  async function install(id, source) {
    await initialize();
    const m = model(id);
    if (!archive || memory < m.minRAM) throw new Error("This device does not meet the configured memory or platform requirements.");
    if (transfer) throw new Error("A model transfer is already in progress.");
    const existing = await installed(id);
    if (await available() < (existing ? 0 : m.bytes) + 230_000_000) throw new Error("Free more disk space before installing this model.");
    if (transfer) throw new Error("A model transfer is already in progress.");
    const abort = new AbortController();
    transfer = { id, abort, phase: "Preparing local runtime", done: 0 };
    const temp = join(folder, `${id}-${randomBytes(8).toString("hex")}.partial`);
    try {
      await ensureRuntime(abort.signal);
      if (!existing) {
        transfer.phase = source ? "Verifying model file" : "Downloading model";
        const input = source ? createReadStream(source) : await networkFile(m.url, abort.signal);
        await copyVerified(input, temp, m.sha256, m.bytes, abort.signal, n => { transfer.done = n; });
        await fs.rename(temp, modelPath(id));
      }
      if (!selected) await select(id);
    } catch (error) {
      if (abort.signal.aborted) throw new Error("Model transfer cancelled.");
      throw error;
    } finally {
      await fs.rm(temp, { force: true });
      transfer = null;
    }
  }

  function stop() {
    request?.abort();
    worker?.child.kill();
    worker = null;
  }

  async function select(id) {
    if (!await installed(id)) throw new Error("Install the model before selecting it.");
    if (request) throw new Error("Stop the current answer before changing models.");
    stop();
    await fs.writeFile(join(folder, "selected"), id, { mode: 0o600 });
    selected = id;
  }

  async function remove(id) {
    await initialize();
    model(id);
    if (transfer?.id === id) throw new Error("Cancel the model transfer first.");
    if (selected === id) {
      if (request) throw new Error("Stop the current answer before removing this model.");
      stop();
      await fs.rm(join(folder, "selected"), { force: true });
      selected = "";
    }
    verified.delete(id);
    await fs.rm(modelPath(id), { force: true });
  }

  async function start(id, signal) {
    if (worker?.id === id) return worker;
    const path = await lookup(runtimeDir, executable).catch(() => null);
    if (!path || !await installed(id)) throw new Error("Install the model and its verified local runtime first.");
    const digest = createHash("sha256");
    const stat = await fs.stat(modelPath(id));
    const fingerprint = [stat.size, stat.mtimeMs, stat.ino].join("/");
    if (verified.get(id) !== fingerprint) {
      await pipeline(createReadStream(modelPath(id)), digest, { signal });
      if (digest.digest("hex") !== model(id).sha256) throw new Error("Model checksum failed. Remove it and install a verified copy.");
      verified.set(id, fingerprint);
    }
    const port = await localPort();
    signal.throwIfAborted();
    const key = randomBytes(24).toString("hex");
    const url = `http://127.0.0.1:${port}`;
    const child = spawn(path, ["--model", modelPath(id), "--host", "127.0.0.1", "--port", String(port),
      "--api-key", key, "--ctx-size", "16384", "--parallel", "1", "--offline", "--no-webui",
      "--reasoning-format", "deepseek", "--reasoning", id === "qwen" ? "off" : "auto",
      "--n-gpu-layers", process.platform === "darwin" ? "99" : "0"], { windowsHide: true, stdio: "ignore" });
    const instance = { id, child, url, key, dead: false };
    const onExit = () => { instance.dead = true; if (worker === instance) worker = null; };
    child.once("error", onExit);
    child.once("exit", onExit);
    worker = instance;
    const deadline = Date.now() + 120_000;
    try {
      while (Date.now() < deadline && !instance.dead) {
        signal.throwIfAborted();
        const health = await fetch(`${url}/health`, {headers: {Authorization: `Bearer ${key}`},
          signal: AbortSignal.any([signal, AbortSignal.timeout(1500)])}).catch(() => null);
        if (health?.ok) return instance;
        await new Promise(resolve => setTimeout(resolve, 250));
      }
      throw new Error("Local model failed to start. Check device memory or reinstall the runtime.");
    } catch (error) {
      child.kill();
      if (worker === instance) worker = null;
      throw error;
    }
  }

  async function chat(messages) {
    await initialize();
    if (request) throw new Error("Another answer is in progress.");
    if (!selected) throw new Error("Install and select a local model first.");
    if (!Array.isArray(messages) || messages.length < 2 || messages.length > 16 ||
        messages.some(m => !m || !["user", "assistant", "system"].includes(m.role) || typeof m.content !== "string") ||
        JSON.stringify(messages).length > 42_000) throw new Error("Copilot context exceeds its local input limit.");
    const id = selected;
    if (memory < model(id).minRAM) throw new Error("This model exceeds the configured memory limit for this device.");
    const abort = new AbortController();
    request = abort;
    const deadline = AbortSignal.any([abort.signal, AbortSignal.timeout(1_800)]);
    // Integrity verification is a one-time local file read and may take longer
    // than the interactive inference budget on a large model. Do not turn a
    // corrupt model into a misleading timeout; verify it with its own bounded
    // startup signal, then enforce the strict budget for inference itself.
    const startup = AbortSignal.any([abort.signal, AbortSignal.timeout(120_000)]);
    let inferenceStarted = false;
    try {
      const { url, key } = await start(id, startup);
      inferenceStarted = true;
      let evidence = [];
      try { evidence = JSON.parse(messages.at(-1).content).evidence || []; } catch { /* general caller */ }
      const ids = Array.isArray(evidence) ? evidence.map(e=>e?.id).filter(id=>typeof id === "string") : [];
      const schema = {type:"object",properties:{text:{type:"string"},sources:{type:"array",items:ids.length ? {type:"string",enum:ids} : {type:"string"},maxItems:ids.length}},required:["text","sources"],additionalProperties:false};
      if (ids.length) schema.properties.sources.minItems = 1;
      const response = await fetch(`${url}/v1/chat/completions`, {
        method: "POST", headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" },
        // Keep local answers interactive; evidence carries the detailed facts.
        body: JSON.stringify({ model: id, messages, temperature: 0.1, max_tokens: 700, response_format:{type:"json_schema",json_schema:{name:"qstudio_copilot",strict:true,schema}} }),
        signal: deadline,
      });
      if (!response.ok) throw new Error("The local inference server could not complete the answer.");
      const content = (await response.json()).choices?.[0]?.message?.content;
      if (typeof content !== "string" || !content.trim()) throw new Error("The model returned no final answer.");
      return content.replace(/<think>[\s\S]*?<\/think>/gi, "").trim();
    } catch (error) {
      if (abort.signal.aborted) throw new Error("Answer cancelled.");
      if (startup.aborted) throw new Error("The local model could not start within 120 seconds.");
      if (deadline.aborted && inferenceStarted) throw new Error("The local model exceeded the 2-second response budget.");
      throw error;
    } finally {
      request = null;
    }
  }
  async function warm() {
    await initialize();
    if (!selected || !await installed(selected)) return false;
    const abort = new AbortController();
    try { await start(selected, abort.signal); return true; }
    catch { return false; }
  }
  return { status, install, select, remove, chat, warm,
    cancel: () => request?.abort(), cancelInstall: () => transfer?.abort.abort(),
    close: () => { transfer?.abort.abort(); stop(); } };
}

module.exports = { createLocalModels };
