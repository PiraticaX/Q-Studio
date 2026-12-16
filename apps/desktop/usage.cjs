const fs = require("node:fs");
const path = require("node:path");
const { randomUUID } = require("node:crypto");

function createUsage({folder, endpoint, version, fetcher = fetch, clock = () => new Date()}) {
  const file = path.join(folder, "usage.json");
  let state = {};
  let pending;
  try {
    const saved = JSON.parse(fs.readFileSync(file, "utf8"));
    if (saved.enabled === true && /^[0-9a-f-]{36}$/.test(saved.id)) state = saved;
  } catch { /* absent or damaged configuration defaults to off */ }
  const url = endpoint ? new URL(endpoint) : null;
  const configured = url?.protocol === "https:" && !url.username && !url.password;
  const status = () => ({enabled: state.enabled === true, configured: !!configured});
  function save(next) {
    const temp = file + ".tmp";
    fs.writeFileSync(temp, JSON.stringify(next), {mode: 0o600});
    fs.renameSync(temp, file);
    state = next;
  }
  function close() { pending?.abort(); }
  async function send() {
    const day = clock().toISOString().slice(0, 10);
    if (!configured || !state.enabled || state.day === day || pending) return;
    const id = state.id;
    const request = new AbortController();
    pending = request;
    try {
      const response = await fetcher(url, {
        method: "POST", headers: {"content-type": "application/json"}, redirect: "error",
        signal: AbortSignal.any([request.signal, AbortSignal.timeout(4000)]),
        body: JSON.stringify({schema_version: 1, event: "app_open", installation_id: id,
          app_version: version, platform: process.platform === "darwin" ? "macos" : "windows", day}),
      });
      if (response.ok && !request.signal.aborted && state.enabled && state.id === id) save({...state, day});
    } finally { if (pending === request) pending = undefined; }
  }
  function consent(enabled) {
    if (enabled && !state.enabled) save({enabled: true, id: randomUUID()});
    if (!enabled) { close(); save({}); }
    if (enabled) send().catch(() => {});
    return status();
  }
  return {status, consent, send, close};
}
module.exports = {createUsage};
