/** One session per signed-in workspace. Pending inference survives route changes. */
import type { Evidence } from './runEvidence';
export type ChatMessage = {role: 'user' | 'assistant'; text: string; sources?: Evidence[]};
export type ChatContext = {j?: any; res?: any; logs: any[]; document?: {title:string; content:string}};
export type ChatSession = {messages: ChatMessage[]; useContext: boolean; input: string; busy: boolean; problem: string; context: ChatContext; trail: string[]};
const sessions = new Map<string, ChatSession>();
const listeners = new Set<() => void>();
export function readChat(key: string): ChatSession {
  if (!sessions.has(key)) {
    let saved: any;
    try { saved = JSON.parse(sessionStorage.getItem('qstudio-chat:'+key) || 'null'); } catch { /* In-memory operation remains available. */ }
    sessions.set(key, {useContext:saved?.useContext !== false,messages: Array.isArray(saved?.messages) ? saved.messages.slice(-80) : [], input: saved?.input || '', busy:false, problem:'', context:{logs:[]}, trail:[]});
  }
  return sessions.get(key)!;
}
export function changeChat(key: string, patch: Partial<ChatSession>) {
  const next = {...readChat(key), ...patch}; sessions.set(key, next);
  try { sessionStorage.setItem('qstudio-chat:'+key, JSON.stringify({messages:next.messages.slice(-80),input:next.input,useContext:next.useContext})); } catch { /* storage full: retain in memory */ }
  listeners.forEach(f => f());
}
export function followRun(key: string, context: ChatContext) {
  const prior = readChat(key);
  const label = context.j ? `Run ${context.j.id}: ${context.j.status}; project ${context.j.project?.name || context.j.project_id || ''}` : '';
  changeChat(key, {context, trail:label && prior.trail.at(-1) !== label ? [...prior.trail.slice(-11),label] : prior.trail});
}
export function subscribeChat(listener: () => void) { listeners.add(listener); return () => {listeners.delete(listener);}; }
export function followDocument(key: string, title: string, content: string) {
  const prior = readChat(key);
  changeChat(key, {context:{logs:[],document:{title,content:content.slice(0,6000)}}, trail:prior.trail.at(-1) === title ? prior.trail : [...prior.trail.slice(-11),title]});
}

export function noteNavigation(key: string, path: string) {
  const prior = readChat(key); const label = `Workspace view: ${path}`;
  if (prior.trail.at(-1) !== label) changeChat(key,{trail:[...prior.trail.slice(-11),label]});
}
