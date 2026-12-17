import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { Project } from './types';
import { draftStorageKey, findDraft, readDraft, writeDraft, type DraftEnvelope, type DraftStorage, type DraftWrite } from './draftStore';
import { commitField, createHistory, draftKey, isEditorDirty, projectIdentity, recordDomainEdit, sameDomain, snapshot, stepHistory, type EditorHistory, type RawFieldDraft } from './projectEditor';

type PersistedDraft = { project: Project; drafts: Record<string, RawFieldDraft>; revision: number; projectKey: string };
const writerId = () => crypto.randomUUID();
function browserStorage(): DraftStorage | null { try { return window.localStorage; } catch { return null; } }
export function activeDraftClientKey(): string | undefined { try { return window.localStorage.getItem('wireless-editor-active-draft-key') ?? undefined; } catch { return undefined; } }

export function useProjectEditor() {
  const [project, setProject] = useState<Project | null>(null);
  const [savedProject, setSavedProject] = useState<Project | null>(null);
  const [persisted, setPersisted] = useState(false);
  const [drafts, setDrafts] = useState<Record<string, RawFieldDraft>>({});
  const [history, setHistory] = useState<EditorHistory>(() => createHistory());
  const [sequence, setSequence] = useState(0);
  const [storageState, setStorageState] = useState<DraftWrite | null>(null);
  const [writerConflict, setWriterConflict] = useState(false);
  const [recovery, setRecovery] = useState<{ status: 'available' | 'old-revision' | 'corrupt'; value?: PersistedDraft; message?: string } | null>(null);
  const currentRef = useRef<Project | null>(null);
  const savedRef = useRef<Project | null>(null);
  const draftsRef = useRef<Record<string, RawFieldDraft>>({});
  const historyRef = useRef<EditorHistory>(createHistory());
  const sequenceRef = useRef(0);
  const identityRef = useRef('');
  const sessionRef = useRef(writerId());
  const clientKeyRef = useRef('');
  const writerRef = useRef(writerId());
  const storageKeyRef = useRef('');
  const takeoverPending = useRef(false);
  const timerRef = useRef<number | null>(null);

  const publish = useCallback((next: Project, nextSaved: Project | null, nextPersisted: boolean, nextDrafts: Record<string, RawFieldDraft>, nextHistory: EditorHistory, nextSequence: number) => {
    currentRef.current = next; savedRef.current = nextSaved; draftsRef.current = nextDrafts; historyRef.current = nextHistory; sequenceRef.current = nextSequence;
    setProject(next); setSavedProject(nextSaved); setPersisted(nextPersisted); setDrafts(nextDrafts); setHistory(nextHistory); setSequence(nextSequence);
  }, []);

  const install = useCallback((value: Project, wasSaved: boolean, options?: { clientKey?: string; savedBaseline?: Project | null; keepRecovery?: boolean }) => {
    const stableClientKey = options?.clientKey ?? crypto.randomUUID();
    const baseline = options && 'savedBaseline' in options ? options.savedBaseline ?? null : structuredClone(value);
    sessionRef.current = writerId();
    identityRef.current = projectIdentity(value, stableClientKey); clientKeyRef.current = stableClientKey;
    storageKeyRef.current = draftStorageKey(identityRef.current, value.schemaVersion, value.revision);
    if (!value.id) { try { window.localStorage.setItem('wireless-editor-active-draft-key', stableClientKey); } catch { /* Draft store reports unavailable below. */ } }
    writerRef.current = writerId(); setWriterConflict(false); setStorageState(null);
    publish(structuredClone(value), baseline, wasSaved, {}, createHistory(), sequenceRef.current + 1);
    if (!options?.keepRecovery) {
      const storage = browserStorage();
      const candidate = storage ? findDraft(storage, identityRef.current, value.schemaVersion, value.revision) : { status: 'corrupt' as const, error: '浏览器本地存储不可用' };
      if (candidate.status === 'found') {
        const item = candidate.value;
        const recovered = { project: item.project as Project, drafts: item.drafts as Record<string, RawFieldDraft>, revision: item.revision, projectKey: item.projectKey };
        setRecovery({ status: candidate.exactRevision ? 'available' : 'old-revision', value: recovered, message: candidate.exactRevision ? undefined : '本地草稿来自旧修订，恢复会创建新工程。' });
      } else if (candidate.status === 'corrupt') setRecovery({ status: 'corrupt', message: candidate.error });
      else setRecovery(null);
    }
  }, [publish]);

  const dirty = useMemo(() => project ? isEditorDirty(project, savedProject, drafts) : false, [project, savedProject, drafts]);
  const hasPendingDraft = useMemo(() => Object.keys(drafts).length > 0, [drafts]);
  const scopeFor = useCallback((entity?: { kind: string; id: string } | null) => entity ? `${entity.kind}:${entity.id}` : 'project', []);
  const getDraft = useCallback((scope: string, field: string) => draftsRef.current[draftKey(scope, field)], []);
  const setRawDraft = useCallback((scope: string, field: string, raw: string, valid: boolean) => {
    const key = draftKey(scope, field), current = draftsRef.current;
    const next = { ...current, [key]: { scope, field, raw, valid } };
    draftsRef.current = next; setDrafts(next); sequenceRef.current += 1; setSequence(sequenceRef.current);
  }, []);
  const clearRawDraft = useCallback((scope: string, field: string) => {
    const key = draftKey(scope, field); if (!(key in draftsRef.current)) return;
    const next = { ...draftsRef.current }; delete next[key]; draftsRef.current = next; setDrafts(next); sequenceRef.current += 1; setSequence(sequenceRef.current);
  }, []);
  const edit = useCallback((updater: (current: Project) => Project) => {
    const current = currentRef.current; if (!current) return null;
    const before = snapshot(current, draftsRef.current), next = updater(current);
    if (sameDomain(current, next)) return current;
    const nextHistory = recordDomainEdit(historyRef.current, before, next);
    publish(next, savedRef.current, persisted, draftsRef.current, nextHistory, sequenceRef.current + 1);
    return next;
  }, [persisted, publish]);
  const setDraftedValue = useCallback((scope: string, field: string, updater: (current: Project) => Project) => {
    const current = currentRef.current; if (!current) return null;
    const key = draftKey(scope, field);
    const nextProject = updater(current);
    const committed = commitField(historyRef.current, snapshot(current, draftsRef.current), scope, field, nextProject);
    publish(committed.snapshot.project, savedRef.current, persisted, committed.snapshot.drafts, committed.history, sequenceRef.current + 1);
    return nextProject;
  }, [persisted, publish]);
  const undo = useCallback(() => {
    const current = currentRef.current; if (!current) return false;
    const result = stepHistory(historyRef.current, snapshot(current, draftsRef.current), 'undo');
    if (!result.snapshot) return false;
    publish(result.snapshot.project, savedRef.current, persisted, result.snapshot.drafts, result.history, sequenceRef.current + 1); return true;
  }, [persisted, publish]);
  const redo = useCallback(() => {
    const current = currentRef.current; if (!current) return false;
    const result = stepHistory(historyRef.current, snapshot(current, draftsRef.current), 'redo');
    if (!result.snapshot) return false;
    publish(result.snapshot.project, savedRef.current, persisted, result.snapshot.drafts, result.history, sequenceRef.current + 1); return true;
  }, [persisted, publish]);
  const markSaved = useCallback((response: Project, submittedSequence: number, expectedSession: string) => {
    if (sessionRef.current !== expectedSession) return 'different-project' as const;
    if (timerRef.current != null) { window.clearTimeout(timerRef.current); timerRef.current = null; }
    const current = currentRef.current; if (!current) return false;
    const oldKey = storageKeyRef.current;
    const metadata = { id: response.id, revision: response.revision, createdAt: response.createdAt, updatedAt: response.updatedAt };
    const unchanged = sequenceRef.current === submittedSequence;
    const storage = browserStorage();
    const next = unchanged ? structuredClone(response) : { ...current, ...metadata };
    const nextIdentity = projectIdentity(next, clientKeyRef.current);
    const nextKey = draftStorageKey(nextIdentity, next.schemaVersion, next.revision);
    if (!unchanged && storage && oldKey !== nextKey) {
      const moved = writeDraft(storage, nextKey, { projectKey: nextIdentity, schemaVersion: next.schemaVersion, revision: next.revision, writerId: writerRef.current, project: next, drafts: draftsRef.current });
      setStorageState(moved);
      if (moved.ok) {
        removeOwnedDraft(storage, oldKey, writerRef.current); takeoverPending.current = false;
      } else if (moved.reason === 'writer-conflict') setWriterConflict(true);
    } else if (unchanged && storage) removeOwnedDraft(storage, oldKey, writerRef.current);
    identityRef.current = nextIdentity;
    storageKeyRef.current = nextKey;
    publish(next, structuredClone(response), true, draftsRef.current, historyRef.current, sequenceRef.current);
    return unchanged ? 'saved' as const : 'new-edits' as const;
  }, [publish]);
  const offerRecovery = useCallback((item: DraftEnvelope, baseProject?: Project) => {
    const recovered = { project: item.project as Project, drafts: item.drafts as Record<string, RawFieldDraft>, revision: item.revision, projectKey: item.projectKey };
    const sameIdentity = Boolean(baseProject && projectIdentity(baseProject, clientKeyRef.current) === item.projectKey);
    const exact = sameIdentity && baseProject?.revision === item.revision;
    setRecovery({ status: exact ? 'available' : 'old-revision', value: recovered, message: exact ? undefined : '本地草稿来自其他工程或旧修订，恢复会创建新工程。' });
  }, []);
  const offerCorruptRecovery = useCallback((message: string) => setRecovery({ status: 'corrupt', message }), []);
  const restoreDraft = useCallback((asNew: boolean) => {
    const item = recovery?.value; const current = currentRef.current; if (!item || !current) return false;
    let restored = structuredClone(item.project);
    const newIdentity = asNew || item.revision !== current.revision || item.projectKey !== identityRef.current;
    sessionRef.current = writerId();
    if (newIdentity) restored = { ...restored, id: '', revision: 0, createdAt: new Date().toISOString(), updatedAt: new Date().toISOString() };
    const baseline = asNew || item.revision !== current.revision || item.projectKey !== identityRef.current ? structuredClone(current) : savedRef.current;
    if (newIdentity) { identityRef.current = projectIdentity(restored, crypto.randomUUID()); clientKeyRef.current = identityRef.current.slice('draft:'.length); storageKeyRef.current = draftStorageKey(identityRef.current, restored.schemaVersion, restored.revision); writerRef.current = writerId(); try { window.localStorage.setItem('wireless-editor-active-draft-key', clientKeyRef.current); } catch { /* Export remains available. */ } }
    else takeoverPending.current = true;
    publish(restored, baseline, Boolean(restored.id), structuredClone(item.drafts), createHistory(), sequenceRef.current + 1);
    setRecovery(null); return true;
  }, [publish, recovery]);
  const dismissRecovery = useCallback(() => setRecovery(null), []);
  const discardDraft = useCallback(() => {
    if (timerRef.current != null) { window.clearTimeout(timerRef.current); timerRef.current = null; }
    const storage = browserStorage();
    if (storage) removeOwnedDraft(storage, storageKeyRef.current, writerRef.current);
    setStorageState(null); setWriterConflict(false);
  }, []);
  const exportDraftJson = useCallback(() => {
    if (!currentRef.current) return '';
    return JSON.stringify({ version: 1, projectKey: identityRef.current, revision: currentRef.current.revision, project: currentRef.current, drafts: draftsRef.current }, null, 2);
  }, []);
  const exportRecoveryJson = useCallback(() => recovery?.value ? JSON.stringify({ version: 1, ...recovery.value }, null, 2) : exportDraftJson(), [exportDraftJson, recovery]);

  useEffect(() => {
    if (!project || !dirty || writerConflict) return;
    if (timerRef.current != null) window.clearTimeout(timerRef.current);
    timerRef.current = window.setTimeout(() => {
      const storage = browserStorage();
      const result = storage ? writeDraft(storage, storageKeyRef.current, { projectKey: identityRef.current, schemaVersion: currentRef.current?.schemaVersion ?? 1, revision: currentRef.current?.revision ?? 0, writerId: writerRef.current, project: currentRef.current, drafts: draftsRef.current }, undefined, takeoverPending.current) : { ok: false as const, reason: 'storage-error' as const, exportJson: exportDraftJson(), error: '浏览器本地存储不可用' };
      if (result.ok) takeoverPending.current = false;
      setStorageState(result);
      if (!result.ok && result.reason === 'writer-conflict') setWriterConflict(true);
    }, 500);
    return () => { if (timerRef.current != null) window.clearTimeout(timerRef.current); };
  }, [project, drafts, dirty, writerConflict, exportDraftJson]);
  useEffect(() => {
    const beforeUnload = (event: BeforeUnloadEvent) => { if (!dirty) return; event.preventDefault(); event.returnValue = ''; };
    const onStorage = (event: StorageEvent) => {
      if (event.key !== storageKeyRef.current || !event.newValue) return;
      try { const other = JSON.parse(event.newValue) as DraftEnvelope; if (other.writerId && other.writerId !== writerRef.current) setWriterConflict(true); } catch { setWriterConflict(true); }
    };
    window.addEventListener('beforeunload', beforeUnload); window.addEventListener('storage', onStorage);
    return () => { window.removeEventListener('beforeunload', beforeUnload); window.removeEventListener('storage', onStorage); };
  }, [dirty]);

  const getCurrentState = () => ({ project: currentRef.current, sequence: sequenceRef.current, sessionKey: sessionRef.current, hasPendingDraft: Object.keys(draftsRef.current).length > 0 });
  return { project, savedProject, persisted, dirty, drafts, hasPendingDraft, sequence, history, canUndo: history.undo.length > 0, canRedo: history.redo.length > 0, storageState, writerConflict, recovery, install, edit, setDraftedValue, getDraft, setRawDraft, clearRawDraft, undo, redo, markSaved, getCurrentState, getSessionKey: () => sessionRef.current, offerRecovery, offerCorruptRecovery, restoreDraft, dismissRecovery, discardDraft, exportDraftJson, exportRecoveryJson, clientKey: clientKeyRef.current, scopeFor };
}

function removeOwnedDraft(storage: DraftStorage, key: string, owner: string) {
  const prior = readDraft(storage, key);
  if (prior.status === 'available' && prior.value.writerId === owner) {
    try { storage.removeItem(key); } catch { /* The server copy remains authoritative after a successful save. */ }
  }
}
