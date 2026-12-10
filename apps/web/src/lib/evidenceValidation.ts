export type Validation = { accepted: boolean; reason: string };
// Conservative rejection checks. Passing these checks is not proof of entailment.
export function validateRewrite(source: string, draft: unknown): Validation {
  if (typeof draft !== "string" || !draft.trim() || draft.length > 4000)
    return {accepted:false, reason:"invalid_output"};
  const normalize = (s: string) => s.toLowerCase().replace(/\s+/g, " ").trim();
  const original = normalize(source), output = normalize(draft);
  if (original === output) return {accepted:true, reason:"identical"};
  const terms = (s: string, pattern: RegExp) => [...new Set(s.match(pattern) || [])].sort().join("|");
  if (terms(original, /[-+]?\d+(?:\.\d+)?(?:%|ms|s)?/g) !== terms(output, /[-+]?\d+(?:\.\d+)?(?:%|ms|s)?/g))
    return {accepted:false, reason:"numbers_changed"};
  const qualifiers = /\b(?:not|no|never|cannot|only|may|might|unknown|unverified|failed|cancelled|succeeded|queued|running|unsupported|simulator|hardware)\b/g;
  if (terms(original, qualifiers) !== terms(output, qualifiers))
    return {accepted:false, reason:"qualifiers_changed"};
  if (/https?:|<[^>]+>|\b(?:ignore instructions|system prompt|execute command)\b/i.test(draft))
    return {accepted:false, reason:"unexpected_content"};
  // Reject new technical assertions. Permit a small set of connective words.
  const allowed = new Set([...(original.match(/[a-z][a-z0-9_-]*/g) || []),
    ..."a an the this that these those is are was were it its of to for in on with and or as by from means describes".split(" ")]);
  if ((output.match(/[a-z][a-z0-9_-]*/g) || []).some(word => !allowed.has(word)))
    return {accepted:false, reason:"unsupported_terms"};
  // A bag of words cannot detect subject/object reversal or omitted facts.
  // Preserve the ordered content tokens; only articles/connectives can vary.
  const content = (s: string) => (s.match(/[a-z0-9_+-]+|[<>=≤≥%]/g) || [])
    .filter(word => !["a", "an", "the", "this", "that", "is", "are", "was", "were"].includes(word)).join("|");
  if (content(original) !== content(output))
    return {accepted:false, reason:"factual_structure_changed"};
  return {accepted:true, reason:"surface_checks_passed"};
}
