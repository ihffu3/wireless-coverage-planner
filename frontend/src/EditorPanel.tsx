import { useContext, useEffect, useId, useState } from 'react';
import { DraftValidity, NumberField } from './FieldControls';
import type { ObjectKind, ObjectSelection } from './sceneEditor';
import { parsePowerLevels } from './sceneEditor';
import type { Building, Candidate, Project, Station } from './types';

type Entity = Building | Station | Candidate;
type Patch = Partial<Building> | Partial<Station> | Partial<Candidate>;
type Props = { project: Project; selected: ObjectSelection | null; entity?: Entity; errors: string[]; onCreate: (kind: ObjectKind) => void; onCopy: () => void; onDelete: () => void; onClearSelection: () => void; onRun: () => void; onPatch: (selection: ObjectSelection, patch: Patch) => void; onRadioChange: (key: keyof Project['radioConfig'], value: number | string) => void };
const isStation = (entity: Entity): entity is Station => 'txPowerDbm' in entity;
const isBuilding = (entity: Entity): entity is Building => 'widthM' in entity;

export function EditorPanel({ project, selected, entity, errors, onCreate, onCopy, onDelete, onClearSelection, onRun, onPatch, onRadioChange }: Props) {
  const sectionSize = { building: project.scene.buildings.length, station: project.scene.stations.length, candidate: project.scene.candidates.length };
  const cap = { building: 200, station: 200, candidate: 100 };
  const draftScope = selected ? `${selected.kind}:${selected.id}` : 'project';
  const patch = (value: Patch) => { if (selected) onPatch(selected, value); };
  return <aside className="right-panel panel editor-panel">
    <div className="panel-heading"><div><span className="eyebrow">属性与场景编辑</span><h2>{entity?.name ?? '仿真参数'}</h2></div>{entity && <div className="selection-actions"><span className="selection-tag">{selected?.kind === 'building' ? '建筑' : selected?.kind === 'station' ? '人工基站' : '候选站点'}</span><button className="icon-button" aria-label="清除对象选择" title="清除对象选择" onClick={onClearSelection}>×</button></div>}</div>
    <div className="entity-actions" aria-label="场景对象编辑操作">
      <button onClick={() => onCreate('building')} disabled={sectionSize.building >= cap.building}>＋ 建筑</button>
      <button onClick={() => onCreate('station')} disabled={sectionSize.station >= cap.station}>＋ 基站</button>
      <button onClick={() => onCreate('candidate')} disabled={sectionSize.candidate >= cap.candidate}>＋ 候选</button>
      {entity && <><button onClick={onCopy}>复制</button><button className="delete-action" onClick={onDelete}>删除</button></>}
    </div>
    <div className="property-fields" key={`${project.id}:${selected?.kind ?? 'project'}:${selected?.id ?? ''}`}>
      {entity && selected ? <>
        <label className="field-label">对象名称<input aria-label="对象名称" value={entity.name} onChange={e => patch({ name: e.target.value })}/></label>
        {isStation(entity) ? <>
          <div className="section-title">基站位置与射频</div>
          <NumberField scope={draftScope} label="位置 X" unit="m" min={0} max={project.scene.widthM} step={0.5} value={entity.x} onChange={x => patch({ x })}/>
          <NumberField scope={draftScope} label="位置 Y" unit="m" min={0} max={project.scene.heightM} step={0.5} value={entity.y} onChange={y => patch({ y })}/>
          <NumberField scope={draftScope} label="天线高度 Z" unit="m" min={0.1} max={500} step={0.5} value={entity.z} onChange={z => patch({ z })}/>
          <NumberField scope={draftScope} label="发射功率" unit="dBm" min={-30} max={60} step={0.5} value={entity.txPowerDbm} onChange={txPowerDbm => patch({ txPowerDbm })}/>
          <NumberField scope={draftScope} label="馈线损耗" unit="dB" min={0} max={100} step={0.5} value={entity.feederLossDb} onChange={feederLossDb => patch({ feederLossDb })}/>
          <label className="toggle-row">基站启用<input type="checkbox" checked={entity.enabled} onChange={e => patch({ enabled: e.target.checked })}/></label>
          <div className="section-title separated">天线方向图</div>
          <label className="field-label">天线类型<select aria-label="天线类型" value={entity.antenna.kind} onChange={e => patch({ antenna: { ...entity.antenna, kind: e.target.value as 'omni' | 'sector' } })}><option value="omni">全向</option><option value="sector">扇区</option></select></label>
          <NumberField scope={draftScope} label="峰值增益" unit="dBi" min={-30} max={40} step={0.5} value={entity.antenna.gainDbi} onChange={gainDbi => patch({ antenna: { ...entity.antenna, gainDbi } })}/>
          <NumberField scope={draftScope} label="方位角" unit="°" min={0} max={359.999} step={1} value={entity.antenna.azimuthDeg} onChange={azimuthDeg => patch({ antenna: { ...entity.antenna, azimuthDeg } })}/>
          <NumberField scope={draftScope} label="下倾角" unit="°" min={0} max={90} step={1} value={entity.antenna.downtiltDeg} onChange={downtiltDeg => patch({ antenna: { ...entity.antenna, downtiltDeg } })}/>
          <NumberField scope={draftScope} label="水平波束宽度" unit="°" min={1} max={360} step={1} value={entity.antenna.hpbwHDeg} onChange={hpbwHDeg => patch({ antenna: { ...entity.antenna, hpbwHDeg } })}/>
          <NumberField scope={draftScope} label="垂直波束宽度" unit="°" min={1} max={180} step={1} value={entity.antenna.hpbwVDeg} onChange={hpbwVDeg => patch({ antenna: { ...entity.antenna, hpbwVDeg } })}/>
          <NumberField scope={draftScope} label="最大衰减" unit="dB" min={0} max={100} step={1} value={entity.antenna.maxAttenuationDb} onChange={maxAttenuationDb => patch({ antenna: { ...entity.antenna, maxAttenuationDb } })}/>
        </> : isBuilding(entity) ? <>
          <div className="section-title">建筑轮廓</div>
          <NumberField scope={draftScope} label="中心 X" unit="m" min={0} max={project.scene.widthM} step={0.5} value={entity.x} onChange={x => patch({ x })}/>
          <NumberField scope={draftScope} label="中心 Y" unit="m" min={0} max={project.scene.heightM} step={0.5} value={entity.y} onChange={y => patch({ y })}/>
          <NumberField scope={draftScope} label="底部高度" unit="m" min={0} max={500} step={0.5} value={entity.baseZ} onChange={baseZ => patch({ baseZ })}/>
          <NumberField scope={draftScope} label="宽度" unit="m" min={0.1} max={project.scene.widthM} step={0.5} value={entity.widthM} onChange={widthM => patch({ widthM })}/>
          <NumberField scope={draftScope} label="深度" unit="m" min={0.1} max={project.scene.heightM} step={0.5} value={entity.depthM} onChange={depthM => patch({ depthM })}/>
          <NumberField scope={draftScope} label="高度" unit="m" min={0.1} max={500} step={0.5} value={entity.heightM} onChange={heightM => patch({ heightM })}/>
          <NumberField scope={draftScope} label="朝向" unit="°" min={0} max={360} step={1} value={entity.yawDeg} onChange={yawDeg => patch({ yawDeg })}/>
          <NumberField scope={draftScope} label="遮挡损耗" unit="dB" min={0} max={100} step={0.5} value={entity.obstructionLossDb} onChange={obstructionLossDb => patch({ obstructionLossDb })}/>
        </> : <>
          <div className="section-title">候选站点位置</div>
          <NumberField scope={draftScope} label="位置 X" unit="m" min={0} max={project.scene.widthM} step={0.5} value={entity.x} onChange={x => patch({ x })}/>
          <NumberField scope={draftScope} label="位置 Y" unit="m" min={0} max={project.scene.heightM} step={0.5} value={entity.y} onChange={y => patch({ y })}/>
          <NumberField scope={draftScope} label="候选高度 Z" unit="m" min={0.1} max={500} step={0.5} value={entity.z} onChange={z => patch({ z })}/>
          <PowerTiers scope={draftScope} value={entity.allowedPowerDbm} onChange={allowedPowerDbm => patch({ allowedPowerDbm })}/>
          <NumberField scope={draftScope} label="候选成本" unit="成本点（非货币）" min={0} max={1e9} step={1} value={entity.cost} onChange={cost => patch({ cost })}/>
        </>}
      </> : <>
        <div className="empty-editor"><b>先添加一个场景对象</b><span>使用上方按钮新增建筑、基站或候选站点，然后在模型中拖动或输入精确坐标。</span></div>
        <div className="section-title">接收网格与仿真参数</div>
        <NumberField scope={draftScope} label="网格步长" unit="m" min={0.5} max={500} step={0.5} value={project.radioConfig.gridStepM} onChange={gridStepM => onRadioChange('gridStepM', gridStepM)}/>
        <NumberField scope={draftScope} label="接收高度" unit="m" min={0} max={500} step={0.5} value={project.radioConfig.receiverHeightM} onChange={receiverHeightM => onRadioChange('receiverHeightM', receiverHeightM)}/>
        <NumberField scope={draftScope} label="覆盖门限" unit="dBm" min={-200} max={100} step={1} value={project.radioConfig.rxThresholdDbm} onChange={rxThresholdDbm => onRadioChange('rxThresholdDbm', rxThresholdDbm)}/>
        <NumberField scope={draftScope} label="SINR覆盖门限" unit="dB" min={-100} max={100} step={1} value={project.radioConfig.sinrThresholdDb} onChange={sinrThresholdDb => onRadioChange('sinrThresholdDb', sinrThresholdDb)}/>
        <div className="section-title separated">无线参数</div>
        <NumberField scope={draftScope} label="频率" unit="GHz" min={0.001} max={100} step={0.1} value={project.radioConfig.frequencyHz / 1e9} onChange={v => onRadioChange('frequencyHz', v * 1e9)}/>
        <NumberField scope={draftScope} label="带宽" unit="MHz" min={0.001} max={1000} step={1} value={project.radioConfig.bandwidthHz / 1e6} onChange={v => onRadioChange('bandwidthHz', v * 1e6)}/>
        <NumberField scope={draftScope} label="噪声系数" unit="dB" min={0} max={30} step={0.5} value={project.radioConfig.noiseFigureDb} onChange={noiseFigureDb => onRadioChange('noiseFigureDb', noiseFigureDb)}/>
        <NumberField scope={draftScope} label="接收天线增益" unit="dBi" min={-30} max={40} step={0.5} value={project.radioConfig.receiverGainDbi} onChange={receiverGainDbi => onRadioChange('receiverGainDbi', receiverGainDbi)}/>
        <NumberField scope={draftScope} label="路径损耗指数 n" unit="—" min={1} max={6} step={0.1} value={project.radioConfig.pathLossExponent} onChange={pathLossExponent => onRadioChange('pathLossExponent', pathLossExponent)}/>
        <NumberField scope={draftScope} label="参考距离 d₀" unit="m" min={1} max={100} step={1} value={project.radioConfig.referenceDistanceM} onChange={referenceDistanceM => onRadioChange('referenceDistanceM', referenceDistanceM)}/>
        {project.radioConfig.model === 'free-space' && <p className="model-note">自由空间模型不使用路径损耗指数 n 和参考距离 d₀；参数会保留，切换模型后生效。</p>}
        <label className="field-label">传播模型<select aria-label="传播模型" value={project.radioConfig.model} onChange={e => onRadioChange('model', e.target.value)}><option value="log-distance">对数距离 + 建筑遮挡</option><option value="free-space">自由空间基线</option></select></label>
      </>}
      {errors.length > 0 && <div className="validation-box" role="alert"><b>参数需要修正</b>{errors.slice(0, 5).map(item => <span key={item}>{item}</span>)}</div>}
    </div>
    <div className="panel-bottom"><span className="muted">{sectionSize.building} 栋建筑 · {sectionSize.station} 个人工基站 · {sectionSize.candidate} 个候选点</span><button className="button primary full" onClick={onRun}>运行仿真</button></div>
  </aside>;
}

function PowerTiers({ value, onChange, scope }: { value: number[]; scope: string; onChange: (next: number[]) => void }) {
  const drafts = useContext(DraftValidity); const id = useId();
  const [text, setText] = useState(() => drafts.get(scope, 'allowedPowerDbm')?.raw ?? value.join(', '));
  useEffect(() => { setText(drafts.get(scope, 'allowedPowerDbm')?.raw ?? value.join(', ')); }, [value, scope, drafts]);
  const parsed = parsePowerLevels(text);
  const invalid = parsed.values === null;
  const errorId = `${id}-error`;
  return <label className="field-label" htmlFor={id}>离散功率档位<input id={id} aria-label="离散功率档位" aria-invalid={invalid} aria-describedby={invalid ? errorId : undefined} value={text} onChange={event => { const nextText = event.target.value; setText(nextText); drafts.set(scope, 'allowedPowerDbm', nextText, parsePowerLevels(nextText).values !== null); }} onBlur={() => { if (parsed.values) { drafts.clear(scope, 'allowedPowerDbm'); if (parsed.values.length !== value.length || parsed.values.some((item, index) => item !== value[index])) onChange(parsed.values); } else drafts.set(scope, 'allowedPowerDbm', text, false); }} placeholder="例如 0, 10, 20, 30"/>{invalid && <small id={errorId} className="field-error">{parsed.error}</small>}</label>;
}
