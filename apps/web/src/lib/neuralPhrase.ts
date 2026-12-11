// Qualified models only: an arbitrary GGUF header may request excessive memory.
import { validateRewrite } from "./evidenceValidation";
const preference = (user: string) => "qstudio.neural.disabled." + user;
const reasoningPreference = (user: string) => "qstudio.neural.reasoning." + user;
export type ReasoningDepth = "fast" | "balanced" | "deep";
export function reasoningDepth(user: string): ReasoningDepth {
  try {
    const value = localStorage.getItem(reasoningPreference(user));
    return value === "fast" || value === "deep" ? value : "balanced";
  } catch { return "balanced"; }
}
export function setReasoningDepth(user: string, value: ReasoningDepth) {
  localStorage.setItem(reasoningPreference(user), value);
  localStorage.setItem("qstudio.model.revision", crypto.randomUUID());
  window.dispatchEvent(new Event("qstudio-model-change"));
}
export function neuralEnabled(user: string) {
  try { return localStorage.getItem(preference(user)) !== "1"; } catch { return false; }
}
export function setNeuralEnabled(user: string, enabled: boolean) {
  localStorage.setItem(preference(user), enabled ? "0" : "1");
  localStorage.setItem("qstudio.model.revision", crypto.randomUUID());
  window.dispatchEvent(new Event("qstudio-model-change"));
}
export type LocalModelProfile = {
  id: string; name: string; sizeLabel: string; license: string; bytes: number; sha256: string;
  status: "qualified" | "planned";
};
// Only the qualified entry is loadable. Planned entries intentionally have no
// checksum: a larger model must be licensed, downloaded by the operator and
// benchmarked before it can be trusted with verified answers.
export const LOCAL_MODEL_CATALOG: LocalModelProfile[] = [
  { id: "smollm2-135m-instruct-q4", name: "SmolLM2-135M-Instruct Q4_K_M", sizeLabel: "135M", license: "Apache-2.0", bytes: 105454432,
    sha256: "2e8040ceae7815abe0dcb3540b9995eaa1fa0d2ca9e797d0a635ae4433c68c2d", status: "qualified" },
  { id: "qwen2.5-0.5b-instruct-q4_k_m", name: "Qwen2.5-0.5B-Instruct Q4_K_M", sizeLabel: "500M", license: "Apache-2.0", bytes: 491400032,
    sha256: "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db", status: "qualified" },
  { id: "slm-1b-instruct-q4", name: "1B instruction model (Q4_K_M)", sizeLabel: "1B", license: "license and checksum required", bytes: 0, sha256: "", status: "planned" },
];
export const qualifiedModel = LOCAL_MODEL_CATALOG[0];
export const neuralHash = qualifiedModel.sha256;
const selectedModelKey = (user: string) => "qstudio.neural.model." + user;
export function selectedNeuralModel(user: string): LocalModelProfile {
  try { return LOCAL_MODEL_CATALOG.find(model => model.id === localStorage.getItem(selectedModelKey(user))) || qualifiedModel; }
  catch { return qualifiedModel; }
}
export function setSelectedNeuralModel(user: string, modelId: string) {
  const model = LOCAL_MODEL_CATALOG.find(candidate => candidate.id === modelId);
  if (!model || model.status !== "qualified") throw new Error("That model is not qualified for local inference.");
  localStorage.setItem(selectedModelKey(user), model.id);
  localStorage.setItem("qstudio.model.revision", crypto.randomUUID());
  window.dispatchEvent(new Event("qstudio-model-change"));
}
const cacheName = (user: string, model = selectedNeuralModel(user)) => "qstudio.local.gguf." + user + "." + model.id;
const slot = "/__device_model__/weights";
export async function hasNeuralModel(user: string) {
  const model = selectedNeuralModel(user);
  if (!user || !globalThis.caches || !await caches.has(cacheName(user, model))) return false;
  const stored = await (await caches.open(cacheName(user, model))).match(slot);
  return stored?.headers.get("X-Model-SHA256") === model.sha256;
}
export async function importNeuralModel(user: string, file: Blob) {
  if (!navigator.locks) throw new Error("This browser cannot safely manage local models.");
  const model = LOCAL_MODEL_CATALOG.find(candidate => candidate.bytes === file.size && candidate.status === "qualified");
  if (!model) throw new Error("Choose the qualified SmolLM2-135M-Instruct Q4_K_M GGUF.");
  return navigator.locks.request(cacheName(user, model), () => importLocked(user, file, model));
}
async function importLocked(user: string, file: Blob, model: LocalModelProfile) {
  if (!user || file.size !== model.bytes) throw new Error(`Choose the qualified ${model.name} GGUF.`);
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", await file.arrayBuffer()));
  if (Array.from(digest, b => b.toString(16).padStart(2, "0")).join("") !== model.sha256)
    throw new Error("The model checksum does not match the qualified weights.");
  await (await caches.open(cacheName(user, model))).put(slot, new Response(file, {headers: {"X-Model-SHA256": model.sha256, "X-Model-ID": model.id}}));
  setSelectedNeuralModel(user, model.id);
  setNeuralEnabled(user, true);
}
export async function removeNeuralModel(user: string) {
  if (!navigator.locks) throw new Error("This browser cannot safely manage local models.");
  return navigator.locks.request("qstudio.local.gguf." + user, async () => {
  setNeuralEnabled(user, false);
  const removed = await caches.delete(cacheName(user));
  setNeuralEnabled(user, false);
  return removed;
  });
}

export async function neuralPhrase(user: string, summary: string, signal: AbortSignal): Promise<string | null> {
  if (!navigator.locks || signal.aborted) return null;
  return navigator.locks.request("qstudio.neural.inference", {ifAvailable:true}, lock =>
    lock ? runInference(user, summary, reasoningDepth(user), signal) : Promise.resolve(null));
}
async function runInference(user: string, summary: string, depth: ReasoningDepth, signal: AbortSignal): Promise<string | null> {
  const revision = localStorage.getItem("qstudio.model.revision");
  if (!neuralEnabled(user) || !summary || summary.length > 3000 || signal.aborted || !await hasNeuralModel(user)) return null;
  const model = selectedNeuralModel(user);
  const stored = await (await caches.open(cacheName(user, model))).match(slot);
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
    worker.postMessage({ mode: "rewrite", weights, summary, depth, modelId: model.id });
  });
}

export type LocalChatMessage = { role: "user" | "assistant"; content: string };
export async function neuralChat(user: string, messages: LocalChatMessage[], signal: AbortSignal): Promise<string | null> {
  if (!navigator.locks || signal.aborted || !messages.length || messages[messages.length - 1].role !== "user") return null;
  return navigator.locks.request("qstudio.neural.inference", {ifAvailable:true}, lock =>
    lock ? runChat(user, messages, signal) : Promise.resolve(null));
}
async function runChat(user: string, messages: LocalChatMessage[], signal: AbortSignal): Promise<string | null> {
  const model = selectedNeuralModel(user);
  if (!neuralEnabled(user) || !await hasNeuralModel(user) || signal.aborted) return null;
  const stored = await (await caches.open(cacheName(user, model))).match(slot);
  if (!stored || signal.aborted) return null;
  const weights = await stored.blob();
  return new Promise(resolve => {
    const worker = new Worker("/assets/local-inference.js");
    const finish = (value: string | null) => { clearTimeout(timer); signal.removeEventListener("abort", stop); worker.terminate(); resolve(value); };
    const stop = () => finish(null); const timer = setTimeout(stop, 90000);
    signal.addEventListener("abort", stop, { once: true }); worker.onerror = stop;
    worker.onmessage = ({data}) => finish(typeof data === "string" ? data.trim() : null);
    worker.postMessage({ mode: "chat", weights, messages, modelId: model.id });
  });
}
