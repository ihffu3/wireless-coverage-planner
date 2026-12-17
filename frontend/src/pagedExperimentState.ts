import type { ExperimentKindFilter, ExperimentScope } from './experimentPresentation';
import type { Experiment, ExperimentSummary, ExperimentSummaryPage, OptimizationResult, SimulationResult } from './types';

export type ExperimentBrowserApi = {
  experimentSummaries: (query: { limit?: number; cursor?: string; projectId?: string; kind?: Experiment['kind'] }, signal?: AbortSignal) => Promise<ExperimentSummaryPage>;
  experiment: (id: string, signal?: AbortSignal) => Promise<Experiment>;
  experimentResult: (id: string, signal?: AbortSignal) => Promise<SimulationResult | OptimizationResult>;
};

export type ExperimentBrowserState = {
  records: ExperimentSummary[];
  selected: Experiment | null;
  selectedResult: SimulationResult | OptimizationResult | null;
  listLoading: boolean;
  detailLoading: boolean;
  error: string;
  scope: ExperimentScope;
  kind: ExperimentKindFilter;
  nextCursor: string | null;
  snapshotAt: string | null;
  pageNumber: number;
};

type CachedPage = { cursor?: string; records: ExperimentSummary[]; nextCursor: string | null };
const EMPTY_STATE: ExperimentBrowserState = {
  records: [], selected: null, selectedResult: null, listLoading: false, detailLoading: false, error: '',
  scope: 'project', kind: 'all', nextCursor: null, snapshotAt: null, pageNumber: 1,
};

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '读取实验记录失败，请重试。';
}

export class ExperimentBrowserController {
  private state: ExperimentBrowserState = { ...EMPTY_STATE };
  private readonly listeners = new Set<() => void>();
  private projectId = '';
  private sessionKey = '';
  private enabled = false;
  private sessionGeneration = 0;
  private listGeneration = 0;
  private detailGeneration = 0;
  private listAbort: AbortController | null = null;
  private detailAbort: AbortController | null = null;
  private pages: CachedPage[] = [];
  private pending: 'next' | 'refresh' | 'filters' | null = null;
  private lastSelectionId: string | null = null;
  private lastFailure: 'list' | 'detail' | null = null;

  constructor(private readonly api: ExperimentBrowserApi) {}

  readonly subscribe = (listener: () => void) => { this.listeners.add(listener); return () => this.listeners.delete(listener); };
  readonly getSnapshot = () => this.state;

  private update(patch: Partial<ExperimentBrowserState>) {
    this.state = { ...this.state, ...patch };
    this.listeners.forEach(listener => listener());
  }

  private abortRequests() {
    this.listAbort?.abort(); this.listAbort = null;
    this.detailAbort?.abort(); this.detailAbort = null;
    this.listGeneration += 1;
    this.detailGeneration += 1;
  }

  configure(projectId: string, sessionKey: string, enabled: boolean) {
    if (projectId === this.projectId && sessionKey === this.sessionKey && enabled === this.enabled) return;
    this.abortRequests();
    this.sessionGeneration += 1;
    this.projectId = projectId;
    this.sessionKey = sessionKey;
    this.enabled = enabled;
    this.pages = [];
    this.pending = null;
    this.lastSelectionId = null;
    this.lastFailure = null;
    this.state = { ...EMPTY_STATE };
    this.listeners.forEach(listener => listener());
    if (enabled) void this.fetchFirst('initial');
  }

  private query(cursor?: string) {
    return {
      limit: 25,
      ...(cursor ? { cursor } : {}),
      ...(this.state.scope === 'project' ? { projectId: this.projectId } : {}),
      ...(this.state.kind !== 'all' ? { kind: this.state.kind } : {}),
    };
  }

  private async fetchFirst(mode: 'initial' | 'refresh' | 'filters') {
    if (!this.enabled) return;
    this.listAbort?.abort();
    const abort = new AbortController(); this.listAbort = abort;
    const session = this.sessionGeneration;
    const request = ++this.listGeneration;
    const expectedSessionKey = this.sessionKey;
    this.pending = mode === 'filters' ? 'filters' : mode === 'refresh' ? 'refresh' : null;
    this.update({ listLoading: true, error: '' });
    try {
      const response = await this.api.experimentSummaries(this.query(), abort.signal);
      if (!this.isListCurrent(session, request, expectedSessionKey, abort)) return;
      if (mode === 'filters' || mode === 'refresh') {
        this.detailAbort?.abort(); this.detailAbort = null; this.detailGeneration += 1;
        this.lastSelectionId = null;
      }
      const cache: CachedPage = { cursor: undefined, records: response.items, nextCursor: response.nextCursor };
      this.pages = [cache];
      this.pending = null;
      this.lastFailure = null;
      this.update({ records: response.items, nextCursor: response.nextCursor, snapshotAt: response.snapshotAt,
        pageNumber: 1, listLoading: false, error: '',
        ...(mode === 'filters' || mode === 'refresh' ? { selected: null, selectedResult: null, detailLoading: false } : {}) });
    } catch (error) {
      if (!this.isListCurrent(session, request, expectedSessionKey, abort)) return;
      this.pending = null;
      this.lastFailure = 'list';
      this.update({ listLoading: false, error: errorMessage(error) });
    }
  }

  private isListCurrent(session: number, request: number, sessionKey: string, abort: AbortController) {
    return this.enabled && session === this.sessionGeneration && sessionKey === this.sessionKey &&
      request === this.listGeneration && !abort.signal.aborted;
  }

  async refresh() { await this.fetchFirst('refresh'); }

  async retry() {
    if (this.lastFailure === 'detail' && this.lastSelectionId) {
      this.select(this.lastSelectionId);
      return;
    }
    await this.refresh();
  }

  setScope(scope: ExperimentScope) {
    if (scope === this.state.scope) return;
    this.detailAbort?.abort(); this.detailAbort = null; this.detailGeneration += 1;
    this.lastSelectionId = null;
    this.state = { ...this.state, scope, pageNumber: 1, records: [], nextCursor: null, snapshotAt: null,
      selected: null, selectedResult: null, detailLoading: false };
    this.pages = []; this.pending = 'filters'; this.listeners.forEach(listener => listener());
    void this.fetchFirst('filters');
  }

  setKind(kind: ExperimentKindFilter) {
    if (kind === this.state.kind) return;
    this.detailAbort?.abort(); this.detailAbort = null; this.detailGeneration += 1;
    this.lastSelectionId = null;
    this.state = { ...this.state, kind, pageNumber: 1, records: [], nextCursor: null, snapshotAt: null,
      selected: null, selectedResult: null, detailLoading: false };
    this.pages = []; this.pending = 'filters'; this.listeners.forEach(listener => listener());
    void this.fetchFirst('filters');
  }

  async nextPage() {
    if (!this.enabled || this.state.listLoading || !this.state.nextCursor || !this.state.snapshotAt) return;
    const cursor = this.state.nextCursor;
    const snapshotAt = this.state.snapshotAt;
    const session = this.sessionGeneration;
    const sessionKey = this.sessionKey;
    this.listAbort?.abort();
    const abort = new AbortController(); this.listAbort = abort;
    const request = ++this.listGeneration;
    this.pending = 'next';
    this.update({ listLoading: true, error: '' });
    try {
      const response = await this.api.experimentSummaries(this.query(cursor), abort.signal);
      if (!this.isListCurrent(session, request, sessionKey, abort)) return;
      if (response.snapshotAt !== snapshotAt) throw new Error('实验快照已变化，请刷新后继续浏览。');
      this.pages = [...this.pages.slice(0, this.state.pageNumber), { cursor, records: response.items, nextCursor: response.nextCursor }];
      this.pending = null;
      this.lastFailure = null;
      this.update({ records: response.items, nextCursor: response.nextCursor, pageNumber: this.state.pageNumber + 1, listLoading: false, error: '' });
    } catch (error) {
      if (!this.isListCurrent(session, request, sessionKey, abort)) return;
      this.pending = null;
      this.lastFailure = 'list';
      this.update({ listLoading: false, error: errorMessage(error) });
    }
  }

  previousPage() {
    if (this.state.listLoading || this.state.pageNumber <= 1) return;
    const previous = this.pages[this.state.pageNumber - 2];
    if (!previous) return;
    this.detailAbort?.abort(); this.detailGeneration += 1; this.detailAbort = null;
    this.lastSelectionId = null;
    this.update({ records: previous.records, nextCursor: previous.nextCursor, pageNumber: this.state.pageNumber - 1,
      selected: null, selectedResult: null, detailLoading: false, error: '' });
  }

  select(id: string) {
    if (!this.enabled) return;
    const summary = this.state.records.find(item => item.id === id);
    if (!summary) return;
    this.lastSelectionId = id;
    this.lastFailure = null;
    this.detailAbort?.abort();
    const abort = new AbortController(); this.detailAbort = abort;
    const session = this.sessionGeneration;
    const sessionKey = this.sessionKey;
    const request = ++this.detailGeneration;
    this.update({ selected: null, selectedResult: null, detailLoading: true, error: '' });
    void this.loadSelection(summary, session, sessionKey, request, abort);
  }

  private isDetailCurrent(session: number, request: number, sessionKey: string, abort: AbortController) {
    return this.enabled && session === this.sessionGeneration && sessionKey === this.sessionKey &&
      request === this.detailGeneration && !abort.signal.aborted;
  }

  private async loadSelection(summary: ExperimentSummary, session: number, sessionKey: string, request: number, abort: AbortController) {
    try {
      const selected = await this.api.experiment(summary.id, abort.signal);
      if (!this.isDetailCurrent(session, request, sessionKey, abort)) return;
      if (selected.id !== summary.id) throw new Error('返回的实验详情与所选记录不匹配。');
      this.update({ selected });
      const result = await this.api.experimentResult(summary.id, abort.signal);
      if (!this.isDetailCurrent(session, request, sessionKey, abort)) return;
      this.update({ selectedResult: result, detailLoading: false, error: '' });
      this.lastFailure = null;
    } catch (error) {
      if (!this.isDetailCurrent(session, request, sessionKey, abort)) return;
      this.lastFailure = 'detail';
      this.update({ detailLoading: false, error: errorMessage(error) });
    }
  }

  reset() {
    if (!this.enabled) return;
    this.detailAbort?.abort(); this.detailAbort = null; this.detailGeneration += 1;
    this.lastSelectionId = null;
    this.state = { ...EMPTY_STATE, listLoading: true };
    this.pages = []; this.pending = 'filters'; this.listeners.forEach(listener => listener());
    void this.fetchFirst('filters');
  }
}
