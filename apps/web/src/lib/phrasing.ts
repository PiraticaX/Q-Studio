export interface PhraseModel {
  format: string; name: string; provenance: string; license: string;
  pairs: [string, string, number][];
}
interface Installed { model: PhraseModel; checksum: string; bytes: number }
const key = (id: string) => "qstudio.phrasing.v1." + id;
const limit = 1_000_000;

function validate(model: PhraseModel) {
  if (model?.format !== "qstudio.bigram/1" ||
      ![model.name, model.license, model.provenance].every(s => typeof s === "string" && s.trim() && s.length <= 200) ||
      !Array.isArray(model.pairs) || !model.pairs.length || model.pairs.length > 35000 ||
      !model.pairs.every(p => Array.isArray(p) && p.length === 3 &&
        p.slice(0, 2).every(w => typeof w === "string" && /^(?:[a-z]{1,80}|\^|\$)$/.test(w)) &&
        Number.isSafeInteger(p[2]) && p[2] > 0 && p[2] <= 1000000))
    throw new Error("Choose a valid Q-Studio English bigram model.");
}
export async function installPhraseModel(id: string, file: Blob): Promise<Installed> {
  if (!id || file.size > limit) throw new Error("The model must be under 1 MB.");
  const bytes = await file.arrayBuffer();
  const model = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes));
  validate(model);
  const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  const installed = { model, bytes: file.size, checksum: Array.from(hash, b => b.toString(16).padStart(2, "0")).join("") };
  localStorage.setItem(key(id), JSON.stringify(installed));
  return installed;
}
export function installedPhraseModel(id: string): Installed | null {
  try {
    const raw = localStorage.getItem(key(id));
    if (!raw || raw.length > limit * 2) return null;
    const item = JSON.parse(raw);
    validate(item.model);
    return item;
  } catch { return null; }
}
export function removePhraseModel(id: string) { localStorage.removeItem(key(id)); }

// Constrained decoding: source words, numbers and qualifiers form one immutable span.
export function phraseSummary(model: PhraseModel, summary: string) {
  if (!summary.trim() || summary.length > 3000) return null;
  const transitions = new Map<string, number>(), totals = new Map<string, number>(), vocab = new Set<string>();
  for (const [a,b,n] of model.pairs) {
    transitions.set(a+" "+b, n); totals.set(a, (totals.get(a) || 0) + n); vocab.add(b);
  }
  function score(sentence: string) {
    const words = [...(sentence.toLowerCase().match(/[a-z]+/g) || []), "$"];
    let prev = "^", value = 0;
    for (const word of words) {
      value += Math.log(((transitions.get(prev+" "+word) || 0) + 0.1) /
        ((totals.get(prev) || 0) + 0.1 * (vocab.size + 1)));
      prev = word;
    }
    return value / words.length;
  }
  return ["The verified answer is", "The available evidence shows", "Q-Studio reports"]
    .map(prefix => { const text = prefix + ": " + summary; return { text, score: score(text) }; })
    .sort((a,b) => b.score - a.score)[0].text;
}
