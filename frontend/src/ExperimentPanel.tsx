import type { Experiment, ExperimentSummary, OptimizationResult, SimulationResult, Stats } from './types';
import {
  experimentKindLabel,
  formatExperimentTime,
  formatMetric,
  formatPercent,
  type ExperimentKindFilter,
  type ExperimentScope,
} from './experimentPresentation';
import type { ExperimentBrowserState } from './pagedExperimentState';
import './experimentPanel.css';

export type ExperimentPanelProps = {
  projectId: string;
  records: ExperimentSummary[];
  selected: ExperimentBrowserState['selected'];
  selectedResult: ExperimentBrowserState['selectedResult'];
  loading: boolean;
  detailLoading?: boolean;
  error: string;
  scope: ExperimentScope;
  kind: ExperimentKindFilter;
  nextCursor: string | null;
  snapshotAt: string | null;
  pageNumber: number;
  onScopeChange: (scope: ExperimentScope) => void;
  onKindChange: (kind: ExperimentKindFilter) => void;
  onNextPage: () => void;
  onPreviousPage: () => void;
  onRefresh: () => void;
  onRetry?: () => void;
  onSelect: (id: string) => void;
  onLoadSnapshot: (experiment: Experiment) => void;
  onExport: (id: string, format: 'json' | 'csv' | 'png' | 'html') => void;
};

const hashText = (hash: string) => hash || '—';

function isOptimizationResult(result: SimulationResult | OptimizationResult): result is OptimizationResult {
  return 'result' in result && 'bestSoFarTrace' in result;
}

function StatsGrid({ stats }: { stats: Stats }) {
  return <dl className="experiment-stats">
    <div><dt>覆盖率</dt><dd>{formatPercent(stats.coverageRatio)}</dd></div>
    <div><dt>有效面积</dt><dd>{formatMetric(stats.validAreaM2, ' m²', 1)}</dd></div>
    <div><dt>已覆盖面积</dt><dd>{formatMetric(stats.coveredAreaM2, ' m²', 1)}</dd></div>
    <div><dt>有效网格点</dt><dd>{formatMetric(stats.validPointCount, ' 点', 0)}</dd></div>
    <div><dt>接收功率 P10</dt><dd>{formatMetric(stats.rxP10Dbm, ' dBm')}</dd></div>
    <div><dt>SINR P10</dt><dd>{formatMetric(stats.sinrP10Db, ' dB')}</dd></div>
    <div><dt>速率上界 P50</dt><dd>{stats.rateP50Bps == null ? '—' : `${formatMetric(stats.rateP50Bps / 1e6, ' Mbps')}`}</dd></div>
    <div><dt>启用基站</dt><dd>{formatMetric(stats.stationCount, ' 站', 0)}</dd></div>
    <div><dt>总发射功率</dt><dd>{formatMetric(stats.totalPowerMw, ' mW')}</dd></div>
  </dl>;
}

export function ExperimentPanel({
  projectId,
  records,
  selected,
  selectedResult,
  loading,
  detailLoading,
  error,
  scope,
  kind,
  nextCursor,
  snapshotAt,
  pageNumber,
  onScopeChange,
  onKindChange,
  onNextPage,
  onPreviousPage,
  onRefresh,
  onRetry,
  onSelect,
  onLoadSnapshot,
  onExport,
}: ExperimentPanelProps) {
  const visibleRecords = records;
  const optimization = selectedResult && isOptimizationResult(selectedResult) ? selectedResult : null;
  const gridResult: SimulationResult | null = selectedResult == null
    ? null
    : isOptimizationResult(selectedResult) ? selectedResult.result : selectedResult;
  const snapshot = selected?.inputSnapshot;
  const radio = snapshot?.radioConfig;

  return <section className="experiment-panel" aria-label="实验记录" aria-busy={loading || detailLoading}>
    <header className="experiment-panel__header">
      <div>
        <span className="experiment-panel__eyebrow">历史结果 · 冻结输入</span>
        <h1>实验记录</h1>
        <p>按不可变快照回看仿真与优化结果；导出实验不会导出或修改当前工程。</p>
      </div>
      <button className="experiment-panel__button experiment-panel__button--secondary" type="button" onClick={onRefresh} disabled={loading}>
        {loading ? '正在刷新…' : '刷新记录'}
      </button>
    </header>

    {error && <div className="experiment-panel__error" role="alert">
      <span>{error}</span>
      <button type="button" onClick={onRetry ?? onRefresh} disabled={loading || detailLoading}>重试</button>
    </div>}

    <div className="experiment-panel__filters">
      <label>工程范围
        <select aria-label="工程范围" value={scope} onChange={event => onScopeChange(event.target.value as ExperimentScope)}>
          <option value="project">当前工程</option><option value="all">全部工程</option>
        </select>
      </label>
      <label>实验类型
        <select aria-label="实验类型" value={kind} onChange={event => onKindChange(event.target.value as ExperimentKindFilter)}>
          <option value="all">全部类型</option><option value="simulation">覆盖仿真</option><option value="optimization">部署优化</option>
        </select>
      </label>
      <span className="experiment-panel__count">本页 {visibleRecords.length} 条</span>
    </div>
    <nav className="experiment-panel__pager" aria-label="实验记录分页">
      <button className="experiment-panel__button" type="button" onClick={onPreviousPage} disabled={loading || pageNumber <= 1}>上一页</button>
      <span aria-live="polite">第 {pageNumber} 页</span>
      <button className="experiment-panel__button" type="button" onClick={onNextPage} disabled={loading || !nextCursor}>下一页</button>
      <span className="experiment-panel__snapshot-time">{snapshotAt ? `快照时间：${formatExperimentTime(snapshotAt)}` : '尚未建立快照'}</span>
    </nav>

    <div className="experiment-panel__layout">
      <aside className="experiment-panel__list" aria-label="实验列表">
        {loading && records.length === 0 ? <div className="experiment-panel__empty" role="status">正在载入实验记录…</div>
          : visibleRecords.length === 0 ? <div className="experiment-panel__empty">
            <strong>{records.length === 0 ? '暂无实验记录' : '没有匹配的实验'}</strong>
            <span>{records.length === 0 ? '成功运行仿真或优化后，记录会保存在这里。' : '调整工程范围或实验类型筛选。'}</span>
            {records.length === 0 && <button className="experiment-panel__button experiment-panel__button--secondary" type="button" onClick={onRefresh} disabled={loading}>重新载入</button>}
          </div> : <ul className="experiment-panel__records">
            {visibleRecords.map(record => <li key={record.id}>
              <button className={`experiment-panel__record ${selected?.id === record.id ? 'is-selected' : ''}`} type="button"
                aria-pressed={selected?.id === record.id} onClick={() => onSelect(record.id)}>
                <span className="experiment-panel__record-top">
                  <strong>{record.projectName || record.projectId}</strong>
                  <span className={`experiment-panel__badge ${record.kind}`}>{experimentKindLabel(record.kind)}</span>
                </span>
                <span className="experiment-panel__record-line">{formatExperimentTime(record.createdAt)}</span>
                <span className="experiment-panel__record-line">覆盖率 {formatPercent(record.summary.coverageRatio)} · {record.summary.stationCount} 站</span>
                <code title={`实验 ID：${record.id}`}>{record.id}</code>
              </button>
            </li>)}
          </ul>}
      </aside>

      <div className="experiment-panel__detail">
        {!selected ? <div className="experiment-panel__empty experiment-panel__detail-empty" aria-live="polite">
          {detailLoading ? <><strong>正在载入实验详情</strong><span>正在读取冻结输入和真实结果。</span></> : <>
          <strong>选择一条实验记录</strong><span>查看冻结输入、统计结果和导出选项。</span>
          </>}
        </div> : <>
          <header className="experiment-panel__detail-header">
            <div className="experiment-panel__detail-title">
              <span className={`experiment-panel__badge ${selected.kind}`}>{experimentKindLabel(selected.kind)}</span>
              <h2>{selected.inputSnapshot.name || selected.projectId}</h2>
              <p>{selected.status === 'succeeded' ? '成功完成' : selected.status} · {formatExperimentTime(selected.createdAt)}</p>
            </div>
            <div className="experiment-panel__actions" aria-label="实验操作">
              <div className="experiment-panel__export-actions" aria-label="导出实验结果">
                {(['json', 'csv', 'png', 'html'] as const).map(format => <button key={format}
                  className="experiment-panel__button experiment-panel__button--secondary" type="button"
                  onClick={() => onExport(selected.id, format)} title={`导出此实验的 ${format.toUpperCase()} 文件`}>
                  导出实验 {format.toUpperCase()}
                </button>)}
              </div>
              <button className="experiment-panel__button experiment-panel__button--primary" type="button" onClick={() => onLoadSnapshot(selected)}>
                载入快照为工程
              </button>
            </div>
          </header>

          <section className="experiment-panel__card" aria-labelledby="experiment-provenance-title">
            <h3 id="experiment-provenance-title">实验来源与输入参数</h3>
            <dl className="experiment-panel__metadata">
              <div><dt>工程快照</dt><dd>{snapshot?.name || selected.projectId}</dd></div>
              <div><dt>工程 ID</dt><dd><code>{selected.projectId}</code></dd></div>
              <div><dt>实验 ID</dt><dd><code>{selected.id}</code></dd></div>
              <div><dt>输入哈希</dt><dd><code title={selected.inputHash}>{hashText(selected.inputHash)}</code></dd></div>
              <div><dt>共同场景哈希</dt><dd><code title={selected.commonInputHash}>{hashText(selected.commonInputHash)}</code></dd></div>
              <div><dt>模型版本</dt><dd>{selected.modelVersion}</dd></div>
              <div><dt>软件版本</dt><dd>{selected.softwareVersion}</dd></div>
              <div><dt>随机种子</dt><dd>{formatMetric(selected.seed, '', 0)}</dd></div>
              <div><dt>工程修订</dt><dd>{formatMetric(snapshot?.revision ?? null, '', 0)}</dd></div>
              <div><dt>场景尺寸</dt><dd>{snapshot ? `${formatMetric(snapshot.scene.widthM, ' m', 1)} × ${formatMetric(snapshot.scene.heightM, ' m', 1)}` : '—'}</dd></div>
              <div><dt>建筑 / 基站 / 候选</dt><dd>{snapshot ? `${snapshot.scene.buildings.length} / ${snapshot.scene.stations.length} / ${snapshot.scene.candidates.length}` : '—'}</dd></div>
              <div><dt>频率 / 带宽</dt><dd>{radio ? `${formatMetric(radio.frequencyHz / 1e9, ' GHz')} / ${formatMetric(radio.bandwidthHz / 1e6, ' MHz', 1)}` : '—'}</dd></div>
              <div><dt>接收高度 / 网格</dt><dd>{radio ? `${formatMetric(radio.receiverHeightM, ' m')} / ${formatMetric(radio.gridStepM, ' m')}` : '—'}</dd></div>
              <div><dt>覆盖门限 / SINR</dt><dd>{radio ? `${formatMetric(radio.rxThresholdDbm, ' dBm')} / ${formatMetric(radio.sinrThresholdDb, ' dB')}` : '—'}</dd></div>
              <div><dt>传播模型</dt><dd>{radio ? `${radio.model} · n=${formatMetric(radio.pathLossExponent, '', 2)} · d₀=${formatMetric(radio.referenceDistanceM, ' m')}` : '—'}</dd></div>
            </dl>
          </section>

          <section className="experiment-panel__card" aria-labelledby="experiment-summary-title">
            <div className="experiment-panel__section-heading"><h3 id="experiment-summary-title">保存的实验统计</h3><span>实验索引中的 summary</span></div>
            <StatsGrid stats={selected.summary}/>
          </section>

          {selected.kind === 'optimization' && <section className="experiment-panel__card" aria-labelledby="experiment-optimization-title">
            <h3 id="experiment-optimization-title">优化约束与目标</h3>
            <dl className="experiment-panel__metadata experiment-panel__optimization-meta">
              <div><dt>基准实验</dt><dd><code>{selected.baselineId || '—'}</code></dd></div>
              <div><dt>站点预算 K</dt><dd>{formatMetric(selected.optimizationSettings?.maxStations ?? null, ' 站', 0)}</dd></div>
              <div><dt>覆盖目标</dt><dd>{selected.optimizationSettings ? formatPercent(selected.optimizationSettings.coverageTarget) : '—'}</dd></div>
              <div><dt>评估上限</dt><dd>{formatMetric(selected.optimizationSettings?.maxEvaluations ?? null, ' 次', 0)}</dd></div>
              <div><dt>时间上限</dt><dd>{formatMetric(selected.optimizationSettings?.timeLimitSeconds ?? null, ' s')}</dd></div>
              <div><dt>覆盖容差</dt><dd>{formatMetric(selected.optimizationSettings?.tolerance ?? null)}</dd></div>
            </dl>
            {!selected.optimizationSettings && <p className="experiment-panel__note">此历史优化记录未包含 settings 元数据。</p>}
          </section>}

          <section className="experiment-panel__card" aria-labelledby="experiment-result-title">
            <div className="experiment-panel__section-heading"><h3 id="experiment-result-title">载入的结果</h3>
              {detailLoading && <span role="status">正在载入…</span>}
            </div>
            {!selectedResult ? <p className="experiment-panel__note">{detailLoading ? '正在读取该实验的真实网格结果。' : '结果数据尚未载入。选择记录后由工作台读取实验结果。'}</p> : <>
              {gridResult && <div className="experiment-panel__grid-note">
                <span>返回网格：{gridResult.grid.columns} × {gridResult.grid.rows} 点</span>
                <span>步长 {formatMetric(gridResult.grid.stepM, ' m')}</span>
                <span>接收高度 {formatMetric(gridResult.grid.receiverHeightM, ' m')}</span>
              </div>}
              <StatsGrid stats={selectedResult.stats}/>
              {optimization && <>
                <div className="experiment-panel__decision-grid">
                  <div><span>基准部署约束</span><strong>{optimization.baselineFeasible ? '满足' : '不满足'}</strong></div>
                  <div><span>方案部署约束</span><strong>{optimization.feasible ? '满足' : '不满足'}</strong></div>
                  <div><span>公平比较</span><strong>{optimization.fairComparison ? '是' : '否'}</strong></div>
                  <div><span>覆盖目标</span><strong>{optimization.targetReached ? '已达到' : '未达到'}</strong></div>
                  <div><span>目标缺口</span><strong>{optimization.targetGap == null ? '—' : formatMetric(optimization.targetGap * 100, ' 个百分点', 2)}</strong></div>
                  <div><span>停止原因</span><strong>{optimization.stopReason || '—'}</strong></div>
                  <div><span>实际评估</span><strong>{formatMetric(optimization.evaluations, ' 次', 0)}</strong></div>
                </div>
                {optimization.comparisonNotes.length > 0 && <ul className="experiment-panel__notes">{optimization.comparisonNotes.map((note, index) => <li key={`${index}-${note}`}>{note}</li>)}</ul>}
                <h4>优化方案基站</h4>
                {optimization.stations.length === 0 ? <p className="experiment-panel__note">优化结果未包含基站。</p> : <div className="experiment-panel__table-wrap"><table className="experiment-panel__table">
                  <thead><tr><th>站点 ID</th><th>坐标 (m)</th><th>高度 (m)</th><th>功率 (dBm)</th><th>状态</th></tr></thead>
                  <tbody>{optimization.stations.map(station => <tr key={station.id}><td><code>{station.id}</code></td>
                    <td>{formatMetric(station.x, '', 1)}, {formatMetric(station.y, '', 1)}</td><td>{formatMetric(station.z, '', 1)}</td>
                    <td>{formatMetric(station.txPowerDbm, '', 1)}</td><td>{station.enabled ? '启用' : '停用'}</td></tr>)}</tbody>
                </table></div>}
                {optimization.bestSoFarTrace.length > 0 && <>
                  <h4>真实 best-so-far 轨迹（最近 10 条）</h4>
                  <div className="experiment-panel__table-wrap"><table className="experiment-panel__table experiment-panel__trace">
                    <thead><tr><th>评估</th><th>阶段</th><th>覆盖率</th><th>SINR P10</th><th>总功率</th><th>成本权重</th></tr></thead>
                    <tbody>{optimization.bestSoFarTrace.slice(-10).map(item => <tr key={`${item.evaluation}-${item.stage}`}>
                      <td>{item.evaluation}</td><td>{item.stage}</td><td>{formatPercent(item.coverageRatio)}</td>
                      <td>{formatMetric(item.sinrP10Db, ' dB')}</td><td>{formatMetric(item.totalPowerMw, ' mW')}</td><td>{formatMetric(item.cost)}</td>
                    </tr>)}</tbody>
                  </table></div>
                </>}
              </>}
            </>}
          </section>

          <details className="experiment-panel__snapshot">
            <summary>查看不可变输入快照 JSON</summary>
            <pre>{JSON.stringify(selected.inputSnapshot, null, 2)}</pre>
          </details>
        </>}
      </div>
    </div>
  </section>;
}
