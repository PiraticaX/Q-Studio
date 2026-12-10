// Qualified models only: an arbitrary GGUF header may request excessive memory.
import { validateRewrite } from "./evidenceValidation";
const preference = (user: string) => "qstudio.neural.disabled." + user;
export function neuralEnabled(user: string) {
  try { return localStorage.getItem(preference(user)) !== "1"; } catch { return false; }
}
export function setNeuralEnabled(user: string, enabled: boolean) {
  localStorage.setItem(preference(user), enabled ? "0" : "1");
  localStorage.setItem("qstudio.model.revision", crypto.randomUUID());
  window.dispatchEvent(new Event("qstudio-model-change"));
}
export const neuralHash = "2e8040ceae7815abe0dcb3540b9995eaa1fa0d2ca9e797d0a635ae4433c68c2d";
const cacheName = (user: string) => "qstudio.local.gguf." + user;
const slot = "/__device_model__/weights";
export async function hasNeuralModel(user: string) {
  if (!user || !globalThis.caches || !await caches.has(cacheName(user))) return false;
  const stored = await (await caches.open(cacheName(user))).match(slot);
  return stored?.headers.get("X-Model-SHA256") === neuralHash;
}
export async function importNeuralModel(user: string, file: Blob) {
  if (!navigator.locks) throw new Error("This browser cannot safely manage local models.");
  return navigator.locks.request(cacheName(user), () => importLocked(user, file));
}
async function importLocked(user: string, file: Blob) {
  if (!user || file.size !== 105454432) throw new Error("Choose the qualified SmolLM2-135M-Instruct Q4_K_M GGUF.");
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", await file.arrayBuffer()));
  if (Array.from(digest, b => b.toString(16).padStart(2, "0")).join("") !== neuralHash)
    throw new Error("The model checksum does not match the qualified weights.");
  await (await caches.open(cacheName(user))).put(slot, new Response(file, {headers: {"X-Model-SHA256": neuralHash}}));
  setNeuralEnabled(user, true);
}
export async function removeNeuralModel(user: string) {
  if (!navigator.locks) throw new Error("This browser cannot safely manage local models.");
  return navigator.locks.request(cacheName(user), async () => {
  setNeuralEnabled(user, false);
  const removed = await caches.delete(cacheName(user));
  setNeuralEnabled(user, false);
  return removed;
  });
}

export async function neuralPhrase(user: string, summary: string, signal: AbortSignal): Promise<string | null> {
  if (!navigator.locks || signal.aborted) return null;
  return navigator.locks.request("qstudio.neural.inference", {ifAvailable:true}, lock =>
    lock ? runInference(user, summary, signal) : Promise.resolve(null));
}
async function runInference(user: string, summary: string, signal: AbortSignal): Promise<string | null> {
  const revision = localStorage.getItem("qstudio.model.revision");
  if (!neuralEnabled(user) || !summary || summary.length > 3000 || signal.aborted || !await hasNeuralModel(user)) return null;
  const stored = await (await caches.open(cacheName(user))).match(slot);
  if (!stored || signal.aborted) return null;
  const weights = await stored.blob();
  if (signal.aborted || revision !== localStorage.getItem("qstudio.model.revision") || !neuralEnabled(user)) return null;
  return new Promise(resolve => {
    const worker = new Worker("/assets/local-inference.js");
    const finish = (value: string | null) => {
      clearTimeout(timer); signal.removeEventListener("abort", stop);
      window.removeEventListener("qstudio-model-change", stop);
      window.removeEventListener("storage", stop);
      worker.terminate(); resolve(value);
    };
    const stop = () => finish(null);
    const timer = setTimeout(stop, 60000);
    signal.addEventListener("abort", stop, { once: true });
    window.addEventListener("qstudio-model-change", stop, {once:true});
    window.addEventListener("storage", stop, {once:true});
    worker.onerror = stop;
    worker.onmessage = ({data}) => finish(validateRewrite(summary, data).accepted ? data.trim() : null);
    worker.postMessage({ weights, summary });
  });
}
