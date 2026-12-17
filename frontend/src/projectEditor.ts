import type { Project } from './types';

export type RawFieldDraft = { scope: string; field: string; raw: string; valid: boolean };
export type EditorSnapshot = { project: Project; drafts: Record<string, RawFieldDraft> };
export type EditorHistory = { undo: EditorSnapshot[]; redo: EditorSnapshot[]; maxSteps: number; maxBytes: number };
export const HISTORY_LIMIT = 50;
export const HISTORY_BYTES = 8 * 1024 * 1024;

export function projectIdentity(project: Project, clientKey: string): string {
  return project.id ? `project:${project.id}` : `draft:${clientKey}`;
}

export function sameDomain(left: Project, right: Project): boolean {
  return JSON.stringify({ name: left.name, scene: left.scene, radioConfig: left.radioConfig }) ===
    JSON.stringify({ name: right.name, scene: right.scene, radioConfig: right.radioConfig });
}

export function isEditorDirty(project: Project, saved: Project | null, drafts: Record<string, RawFieldDraft>): boolean {
  return Object.values(drafts).some(draft => !draft.valid || draft.raw !== '') || Boolean(saved && !sameDomain(project, saved));
}

export function snapshot(project: Project, drafts: Record<string, RawFieldDraft>): EditorSnapshot {
  return { project: structuredClone(project), drafts: structuredClone(drafts) };
}

export function createHistory(maxSteps = HISTORY_LIMIT, maxBytes = HISTORY_BYTES): EditorHistory {
  return { undo: [], redo: [], maxSteps, maxBytes };
}

function sizeOf(items: EditorSnapshot[]): number {
  return items.reduce((sum, item) => sum + new TextEncoder().encode(JSON.stringify(item)).byteLength, 0);
}

export function pushHistory(history: EditorHistory, current: EditorSnapshot): EditorHistory {
  const undo = [...history.undo, snapshot(current.project, current.drafts)].slice(-history.maxSteps);
  return limitHistory({ ...history, undo, redo: [] });
}

export function recordDomainEdit(history: EditorHistory, before: EditorSnapshot, after: Project): EditorHistory {
  return sameDomain(before.project, after) ? history : pushHistory(history, before);
}

export function restoreSnapshot(current: Project, saved: EditorSnapshot): EditorSnapshot {
  return {
    project: { ...structuredClone(saved.project), id: current.id, revision: current.revision, createdAt: current.createdAt, updatedAt: current.updatedAt },
    drafts: structuredClone(saved.drafts),
  };
}

export function stepHistory(history: EditorHistory, current: EditorSnapshot, direction: 'undo' | 'redo') {
  const source = history[direction];
  if (!source.length) return { history, snapshot: null as EditorSnapshot | null };
  const target = source[source.length - 1];
  const other = direction === 'undo' ? 'redo' : 'undo';
  const next = limitHistory({ ...history, [direction]: source.slice(0, -1), [other]: [...history[other], snapshot(current.project, current.drafts)].slice(-history.maxSteps) });
  return { history: next, snapshot: restoreSnapshot(current.project, target) };
}

export function mergeSavedResponse(current: Project, submittedSequence: number, currentSequence: number, response: Project): { project: Project; saved: Project; unchanged: boolean } {
  const unchanged = submittedSequence === currentSequence;
  const metadata = { id: response.id, revision: response.revision, createdAt: response.createdAt, updatedAt: response.updatedAt };
  return {
    project: unchanged ? { ...response } : { ...current, ...metadata },
    saved: structuredClone(response),
    unchanged,
  };
}

export function draftKey(scope: string, field: string): string { return `${scope}\u001f${field}`; }

export function commitField(history: EditorHistory, current: EditorSnapshot, scope: string, field: string, nextProject: Project): { history: EditorHistory; snapshot: EditorSnapshot } {
  const drafts = { ...current.drafts };
  delete drafts[draftKey(scope, field)];
  return { history: pushHistory(history, snapshot(current.project, drafts)), snapshot: snapshot(nextProject, drafts) };
}

function limitHistory(history: EditorHistory): EditorHistory {
  const undo = [...history.undo], redo = [...history.redo];
  while (undo.length + redo.length > history.maxSteps || sizeOf(undo) + sizeOf(redo) > history.maxBytes) {
    if (undo.length) undo.shift(); else if (redo.length) redo.shift(); else break;
  }
  return { ...history, undo, redo };
}
