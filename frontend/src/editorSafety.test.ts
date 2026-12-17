import { describe, expect, it } from 'vitest';
import {
  commitField, createHistory, draftKey, pushHistory, snapshot, stepHistory,
  type EditorSnapshot,
} from './projectEditor';
import {
  draftStorageKey, readDraft, writeDraft, type DraftEnvelope, type DraftStorage,
} from './draftStore';
import type { Project } from './types';

function project(): Project {
  return {
    id: 'p1', name: 'QA project', schemaVersion: 1, revision: 4,
    createdAt: 'created', updatedAt: 'updated',
    scene: { widthM: 100, heightM: 80, buildings: [], stations: [], candidates: [] },
    radioConfig: {
      frequencyHz: 2.4e9, bandwidthHz: 20e6, noiseFigureDb: 7, receiverGainDbi: 0,
      gridStepM: 5, receiverHeightM: 1.5, rxThresholdDbm: -95, sinrThresholdDb: 5,
      model: 'log-distance', pathLossExponent: 2.7, referenceDistanceM: 1,
    },
  };
}

function memoryStorage(initial: Record<string, string> = {}): DraftStorage {
  const values = new Map(Object.entries(initial));
  return {
    get length() { return values.size; },
    key: index => [...values.keys()][index] ?? null,
    getItem: key => values.get(key) ?? null,
    setItem: (key, value) => { values.set(key, value); },
    removeItem: key => { values.delete(key); },
  };
}

function envelope(overrides: Partial<DraftEnvelope> = {}): DraftEnvelope {
  return {
    version: 1, projectKey: 'project:p1', schemaVersion: 1, revision: 4,
    writerId: 'writer-one', writtenAt: 1_000, project: project(), drafts: {},
    ...overrides,
  };
}

function totalHistoryBytes(history: ReturnType<typeof createHistory>): number {
  const encoder = new TextEncoder();
  return [...history.undo, ...history.redo].reduce(
    (total, item) => total + encoder.encode(JSON.stringify(item)).byteLength,
    0,
  );
}

describe('editor safety boundaries', () => {
  it('keeps at most 50 snapshots and evicts old entries to honor the byte cap', () => {
    let bySteps = createHistory();
    for (let index = 0; index < 60; index += 1) {
      bySteps = pushHistory(bySteps, snapshot({ ...project(), name: `step-${index}` }, {}));
    }
    expect(bySteps.undo).toHaveLength(50);
    expect(bySteps.undo[0].project.name).toBe('step-10');
    expect(bySteps.undo.at(-1)?.project.name).toBe('step-59');

    const maxBytes = 2_500;
    let byBytes = createHistory(50, maxBytes);
    for (let index = 0; index < 8; index += 1) {
      byBytes = pushHistory(byBytes, snapshot({ ...project(), name: `entry-${index}-${'x'.repeat(500)}` }, {}));
    }
    expect(byBytes.undo.length).toBeGreaterThan(0);
    expect(byBytes.undo.length).toBeLessThan(8);
    expect(totalHistoryBytes(byBytes)).toBeLessThanOrEqual(maxBytes);
  });

  it('deep-copies project and raw field drafts across snapshots and history', () => {
    const source = project();
    const sourceDrafts = { [draftKey('station:s1', 'x')]: {
      scope: 'station:s1', field: 'x', raw: '12', valid: false,
    } };
    const first = snapshot(source, sourceDrafts);
    const history = pushHistory(createHistory(), first);
    source.radioConfig.gridStepM = 20;
    sourceDrafts[draftKey('station:s1', 'x')].raw = 'changed';
    first.project.scene.widthM = 900;
    first.drafts[draftKey('station:s1', 'x')].raw = 'mutated snapshot';

    expect(history.undo[0].project.radioConfig.gridStepM).toBe(5);
    expect(history.undo[0].project.scene.widthM).toBe(100);
    expect(history.undo[0].drafts[draftKey('station:s1', 'x')].raw).toBe('12');
  });

  it('undoes a committed number without restoring its raw text while keeping other drafts', () => {
    const original = project();
    const committedField = draftKey('project', 'radioConfig.gridStepM');
    const otherField = draftKey('station:s1', 'txPowerDbm');
    const before: EditorSnapshot = snapshot(original, {
      [committedField]: { scope: 'project', field: 'radioConfig.gridStepM', raw: '7.5', valid: true },
      [otherField]: { scope: 'station:s1', field: 'txPowerDbm', raw: '-', valid: false },
    });
    const committed = commitField(createHistory(), before, 'project', 'radioConfig.gridStepM', {
      ...original, radioConfig: { ...original.radioConfig, gridStepM: 7.5 },
    });
    const undone = stepHistory(committed.history, committed.snapshot, 'undo').snapshot!;

    expect(undone.project.radioConfig.gridStepM).toBe(5);
    expect(undone.drafts[committedField]).toBeUndefined();
    expect(undone.drafts[otherField]).toEqual({
      scope: 'station:s1', field: 'txPowerDbm', raw: '-', valid: false,
    });
  });

  it('rejects valid JSON whose project shape is damaged', () => {
    const key = draftStorageKey('project:p1', 1, 4);
    const damaged = envelope({ project: {
      ...project(), scene: { ...project().scene, candidates: 'not-an-array' },
    } as unknown as Project });
    const storage = memoryStorage({ [key]: JSON.stringify(damaged) });

    expect(JSON.parse(storage.getItem(key)!)).toBeTruthy();
    expect(readDraft(storage, key).status).toBe('corrupt');
  });

  it('rejects a project missing a required radio model field', () => {
    const key = draftStorageKey('project:p1', 1, 4);
    const damagedProject = { ...project(), radioConfig: {
      ...project().radioConfig, model: undefined,
    } } as unknown as Project;
    const storage = memoryStorage({ [key]: JSON.stringify(envelope({ project: damagedProject })) });

    expect(readDraft(storage, key).status).toBe('corrupt');
  });

  it('does not replace a structurally damaged but parseable draft during autosave', () => {
    const key = draftStorageKey('project:p1', 1, 4);
    const damaged = JSON.stringify(envelope({ drafts: [] as unknown as DraftEnvelope['drafts'] }));
    const storage = memoryStorage({ [key]: damaged });

    const result = writeDraft(storage, key, envelope({ writerId: 'writer-two',
      project: { ...project(), name: 'new editor value' } }));

    expect(result.ok).toBe(false);
    expect(storage.getItem(key)).toBe(damaged);
  });

  it('preserves non-JSON draft bytes instead of overwriting them during autosave', () => {
    const key = draftStorageKey('project:p1', 1, 4);
    const original = '\u0000corrupt local draft bytes\u00ff';
    const storage = memoryStorage({ [key]: original });

    const result = writeDraft(storage, key, envelope({ writerId: 'writer-two',
      project: { ...project(), name: 'new editor value' } }));

    expect(result.ok).toBe(false);
    expect(storage.getItem(key)).toBe(original);
  });

  it('requires a non-empty stable client key for an unsaved project', () => {
    const unsaved = { ...project(), id: '', revision: 0 };
    const key = draftStorageKey('draft:', 1, 0);
    const storage = memoryStorage({ [key]: JSON.stringify(envelope({
      projectKey: 'draft:', revision: 0, project: unsaved,
    })) });

    expect(readDraft(storage, key).status).toBe('corrupt');
  });

  it.each([
    ['project identity', envelope({ projectKey: 'project:p2' })],
    ['project revision', envelope({ revision: 5, project: { ...project(), revision: 5 } })],
  ])('rejects a draft whose storage key disagrees with its %s', (_label, value) => {
    const targetKey = draftStorageKey('project:p1', 1, 4);
    const storage = memoryStorage({ [targetKey]: JSON.stringify(value) });

    expect(readDraft(storage, targetKey).status).toBe('corrupt');
  });

  it('never lets a different writer replace a draft just because it is over 30 seconds old', () => {
    const key = draftStorageKey('project:p1', 1, 4);
    const storage = memoryStorage();
    const first = envelope({ writtenAt: 1_000 });
    expect(writeDraft(storage, key, first)).toMatchObject({ ok: true });

    const laterWriter = envelope({ writerId: 'writer-two', writtenAt: 32_000,
      project: { ...project(), name: 'second tab content' } });
    const result = writeDraft(storage, key, laterWriter);

    expect(result).toMatchObject({ ok: false, reason: 'writer-conflict' });
    expect(readDraft(storage, key)).toMatchObject({
      status: 'available', value: { writerId: 'writer-one', project: { name: 'QA project' } },
    });
  });
});
