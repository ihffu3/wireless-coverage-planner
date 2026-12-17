import type { Project } from './types';
import { placementError } from './sceneEditor';

export function isFiniteWithinRange(value: number, min: number, max: number): boolean {
  return Number.isFinite(value) && value >= min && value <= max;
}

export function validateProject(project: Project): string[] {
  const errors: string[] = [];
  const { scene, radioConfig: radio } = project;
  if (!(scene.widthM > 0 && scene.widthM <= 5000 && scene.heightM > 0 && scene.heightM <= 5000)) errors.push('场景长宽必须在 0 至 5000 m 之间');
  for (const station of scene.stations) {
    if (station.x < 0 || station.x > scene.widthM || station.y < 0 || station.y > scene.heightM || station.z <= 0 || station.z > 500) errors.push(`${station.name}的位置或高度超出场景范围`);
    if (!isFiniteWithinRange(station.txPowerDbm, -30, 60)) errors.push('基站功率必须在 -30 至 60 dBm 之间');
    if (!isFiniteWithinRange(station.feederLossDb, 0, 100)) errors.push('馈线损耗必须在 0 至 100 dB 之间');
    const antenna = station.antenna;
    if (!isFiniteWithinRange(antenna.gainDbi, -30, 40)) errors.push('天线增益必须在 -30 至 40 dBi 之间');
    if (!isFiniteWithinRange(antenna.azimuthDeg, 0, 359.999999) || !isFiniteWithinRange(antenna.downtiltDeg, 0, 90)) errors.push('天线方位角或下倾角超出有效范围');
    if (!(antenna.hpbwHDeg > 0 && antenna.hpbwHDeg <= 360 && antenna.hpbwVDeg > 0 && antenna.hpbwVDeg <= 180)) errors.push('天线水平/垂直波束宽度必须大于 0');
    if (!isFiniteWithinRange(antenna.maxAttenuationDb, 0, 100)) errors.push('天线最大衰减必须在 0 至 100 dB 之间');
    const geometryError = placementError(project, { kind: 'station', id: station.id }, station.x, station.y, station.z);
    if (geometryError) errors.push(geometryError);
  }
  for (const building of scene.buildings) {
    if (building.widthM <= 0 || building.depthM <= 0 || building.heightM <= 0) errors.push(`${building.name}的尺寸必须大于 0`);
    if (!isFiniteWithinRange(building.baseZ, 0, 500) || !isFiniteWithinRange(building.obstructionLossDb, 0, 100) || !isFiniteWithinRange(building.yawDeg, 0, 360)) errors.push(`${building.name}的高度、朝向或遮挡损耗无效`);
    const a = building.yawDeg * Math.PI / 180;
    const halfX = (Math.abs(Math.cos(a) * building.widthM) + Math.abs(Math.sin(a) * building.depthM)) / 2;
    const halfY = (Math.abs(Math.sin(a) * building.widthM) + Math.abs(Math.cos(a) * building.depthM)) / 2;
    if (building.x - halfX < 0 || building.y - halfY < 0 || building.x + halfX > scene.widthM || building.y + halfY > scene.heightM) errors.push('建筑必须完整位于场景边界内');
    const geometryError = placementError(project, { kind: 'building', id: building.id }, building.x, building.y, building.baseZ);
    if (geometryError && geometryError.includes('重叠')) errors.push(geometryError);
  }
  for (const candidate of scene.candidates) {
    if (!isFiniteWithinRange(candidate.x, 0, scene.widthM) || !isFiniteWithinRange(candidate.y, 0, scene.heightM) || !isFiniteWithinRange(candidate.z, 0.000001, 500)) errors.push(`${candidate.name}的位置或高度超出场景范围`);
    if (!candidate.allowedPowerDbm.length || candidate.allowedPowerDbm.length > 20 || candidate.allowedPowerDbm.some(power => !isFiniteWithinRange(power, -30, 60)) || new Set(candidate.allowedPowerDbm).size !== candidate.allowedPowerDbm.length) errors.push(`${candidate.name}的离散功率档位需为 1 至 20 个唯一值，且位于 -30 至 60 dBm`);
    if (!Number.isFinite(candidate.cost) || candidate.cost < 0) errors.push(`${candidate.name}的成本点必须大于等于 0`);
    const geometryError = placementError(project, { kind: 'candidate', id: candidate.id }, candidate.x, candidate.y, candidate.z);
    if (geometryError) errors.push(geometryError);
  }
  if (!Number.isFinite(radio.gridStepM) || radio.gridStepM < 0.5 || radio.gridStepM > 500) errors.push('网格步长必须在 0.5 至 500 m 之间');
  if (!isFiniteWithinRange(radio.receiverHeightM, 0, 500)) errors.push('接收高度必须在 0 至 500 m 之间');
  if (!(radio.frequencyHz >= 1e6 && radio.frequencyHz <= 1e11)) errors.push('频率必须在 1 MHz 至 100 GHz 之间');
  if (!(radio.bandwidthHz > 0 && radio.bandwidthHz <= 1e9)) errors.push('带宽必须大于 0 且不超过 1000 MHz');
  if (!isFiniteWithinRange(radio.receiverGainDbi, -30, 40)) errors.push('接收天线增益必须在 -30 至 40 dBi 之间');
  if (!isFiniteWithinRange(radio.noiseFigureDb, 0, 30)) errors.push('接收机噪声系数必须在 0 至 30 dB 之间');
  if (!isFiniteWithinRange(radio.rxThresholdDbm, -200, 100)) errors.push('接收功率门限必须在 -200 至 100 dBm 之间');
  if (!isFiniteWithinRange(radio.sinrThresholdDb, -100, 100)) errors.push('SINR门限必须在 -100 至 100 dB 之间');
  if (!isFiniteWithinRange(radio.pathLossExponent, 1, 6)) errors.push('路径损耗指数必须在 1 至 6 之间');
  if (!isFiniteWithinRange(radio.referenceDistanceM, 1, 100)) errors.push('参考距离必须在 1 至 100 m 之间');
  const points = Math.ceil(scene.widthM / radio.gridStepM) * Math.ceil(scene.heightM / radio.gridStepM);
  if (points > 100000) errors.push(`当前网格约 ${points.toLocaleString()} 个点，超过 100,000 上限；请手动调粗网格`);
  if (scene.buildings.length > 200 || scene.stations.length > 200 || scene.candidates.length > 100) errors.push('场景对象数量超过接口上限');
  return errors;
}
