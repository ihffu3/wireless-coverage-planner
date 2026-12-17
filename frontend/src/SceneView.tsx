import { useEffect, useRef } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { fromThree, toThree, yawToThree } from './coordinates';
import { interpolateHeatColor } from './heatmap';
import { diagnosticColor } from './diagnosticPresentation';
import { cameraTarget } from './cameraState';
import { syncSceneObjects, type SceneObjectRecord, type SceneObjectSpec } from './sceneObjects';
import { disposeSceneResources, edgesFromBoxGeometry, isDragSessionCurrent, nearestSceneIntersection, scaleReferenceMeters } from './sceneRuntime';
import type { Building, Candidate, Project, SimulationResult, Station } from './types';

type ObjectKind = 'building' | 'station' | 'candidate';
type Props = {
  project: Project;
  projectKey?: string;
  result: SimulationResult | null;
  metric: 'rxDbm' | 'sinrDb' | 'rateUpperBoundBps' | 'coverageClass';
  selected: { kind: ObjectKind; id: string } | null;
  onSelect: (kind: ObjectKind, id: string) => void;
  onProbe: (point: SimulationResult['points'][number]) => void;
  onMove: (kind: ObjectKind, id: string, x: number, y: number) => boolean;
  editMode: boolean;
  topView: boolean;
  cameraRevision: number;
  layers: { building: boolean; station: boolean; candidate: boolean; heatmap: boolean };
};

type Entity = THREE.Group & {
  pickTargets: THREE.Object3D[];
  dragTarget: THREE.Object3D;
  geometryKey: string;
  materialKey: string;
};
type DragState = { entity: Entity; kind: ObjectKind; id: string; original: THREE.Vector3; pointerId: number; projectKey: string };
type Runtime = {
  renderer: THREE.WebGLRenderer;
  scene: THREE.Scene;
  camera: THREE.PerspectiveCamera;
  controls: OrbitControls;
  raycaster: THREE.Raycaster;
  entities: Map<string, SceneObjectRecord<Entity>>;
  heatmap: THREE.Points | null;
  heatmapKey: { result: SimulationResult; metric: Props['metric'] } | null;
  drag: DragState | null;
  projectKey: string;
};
const ranges = { rxDbm: [-110, -40], sinrDb: [-10, 30], rateUpperBoundBps: [0, 200e6] } as const;
const objectKey = (kind: ObjectKind, id: string) => `${kind}:${id}`;
const signature = (value: unknown) => JSON.stringify(value);
const projectSessionKey = (props: Props) => props.projectKey ?? props.project.id ?? props.project.createdAt;

function cancelRuntimeDrag(runtime: Runtime, renderer: THREE.WebGLRenderer, editMode: boolean): void {
  const drag = runtime.drag; if (!drag) return;
  runtime.drag = null; drag.entity.position.copy(drag.original); runtime.controls.enabled = true; runtime.controls.enableRotate = !editMode;
  if (renderer.domElement.hasPointerCapture(drag.pointerId)) {
    try { renderer.domElement.releasePointerCapture(drag.pointerId); } catch { /* The browser may already have released capture. */ }
  }
}

function buildingSpec(item: Building, selected: boolean): SceneObjectSpec<Entity> {
  const geometryKey = signature([item.widthM, item.heightM, item.depthM]);
  const transformKey = signature([item.x, item.y, item.baseZ, item.heightM, item.yawDeg]);
  const materialKey = selected ? 'selected' : 'building';
  return {
    key: objectKey('building', item.id), geometryKey, transformKey, materialKey,
    create: () => {
      const group = new THREE.Group() as Entity;
      const mesh = new THREE.Mesh(new THREE.BoxGeometry(item.widthM, item.heightM, item.depthM), new THREE.MeshStandardMaterial({ color: selected ? '#f0ad4e' : '#b8c5ce', roughness: 0.78 }));
      group.add(mesh); group.pickTargets = [mesh]; group.dragTarget = group;
      return group;
    },
    updateGeometry: group => { const mesh = group.children[0] as THREE.Mesh; const old = mesh.geometry; mesh.geometry = new THREE.BoxGeometry(item.widthM, item.heightM, item.depthM); old.dispose(); group.geometryKey = geometryKey; },
    updateTransform: group => { const p = toThree({ x: item.x, y: item.y, z: item.baseZ + item.heightM / 2 }); group.position.set(p.x, p.y, p.z); group.rotation.y = yawToThree(item.yawDeg) * Math.PI / 180; },
    updateMaterial: group => { ((group.children[0] as THREE.Mesh).material as THREE.MeshStandardMaterial).color.set(selected ? '#f0ad4e' : '#b8c5ce'); group.materialKey = materialKey; },
    dispose: group => disposeSceneResources(group),
  };
}

function stationSpec(item: Station, selected: boolean, editMode: boolean): SceneObjectSpec<Entity> {
  const height = Math.max(1, item.z - 6);
  const geometryKey = signature([height, editMode]);
  const transformKey = signature([item.x, item.y, item.z]);
  const materialKey = signature([selected, item.enabled]);
  return {
    key: objectKey('station', item.id), geometryKey, transformKey, materialKey,
    create: () => {
      const group = new THREE.Group() as Entity;
      const icon = new THREE.Mesh(new THREE.CylinderGeometry(1.8, 2.4, 6, 12), new THREE.MeshStandardMaterial({ color: selected ? '#e27a36' : item.enabled ? '#2458a6' : '#758293' }));
      icon.position.y = item.z + 3; group.add(icon);
      const mast = new THREE.Mesh(new THREE.CylinderGeometry(0.28, 0.42, height, 8), new THREE.MeshStandardMaterial({ color: '#526477' }));
      mast.position.y = item.z / 2 + 3; group.add(mast);
      const pickTargets: THREE.Object3D[] = [icon];
      if (editMode) {
        const handle = new THREE.Mesh(new THREE.SphereGeometry(6, 8, 6), new THREE.MeshBasicMaterial({ visible: false }));
        handle.position.y = item.z + 3; handle.userData.dragTarget = group; group.add(handle); pickTargets.unshift(handle);
      }
      group.pickTargets = pickTargets; group.dragTarget = group;
      return group;
    },
    updateGeometry: group => {
      const mast = group.children[1] as THREE.Mesh; const old = mast.geometry; mast.geometry = new THREE.CylinderGeometry(0.28, 0.42, height, 8); old.dispose();
      if (editMode && group.children.length < 3) { const handle = new THREE.Mesh(new THREE.SphereGeometry(6, 8, 6), new THREE.MeshBasicMaterial({ visible: false })); handle.userData.dragTarget = group; group.add(handle); group.pickTargets.unshift(handle); }
      if (!editMode && group.children.length > 2) { const handle = group.children[2]; group.remove(handle); disposeSceneResources(handle); group.pickTargets = group.pickTargets.filter(target => target !== handle); }
      const handle = group.children[2]; if (editMode && handle) handle.position.y = item.z + 3;
      group.geometryKey = geometryKey;
    },
    updateTransform: group => { group.position.set(item.x, 0, -item.y); group.children[0].position.y = item.z + 3; group.children[1].position.y = item.z / 2 + 3; const handle = group.children[2]; if (handle) handle.position.y = item.z + 3; },
    updateMaterial: group => { ((group.children[0] as THREE.Mesh).material as THREE.MeshStandardMaterial).color.set(selected ? '#e27a36' : item.enabled ? '#2458a6' : '#758293'); group.materialKey = materialKey; },
    dispose: group => disposeSceneResources(group),
  };
}

function candidateSpec(item: Candidate, selected: boolean, editMode: boolean): SceneObjectSpec<Entity> {
  const geometryKey = signature(editMode ? ['sphere', true] : ['sphere', false]);
  const transformKey = signature([item.x, item.y, item.z]);
  const materialKey = selected ? 'selected' : 'candidate';
  return {
    key: objectKey('candidate', item.id), geometryKey, transformKey, materialKey,
    create: () => {
      const group = new THREE.Group() as Entity;
      const mesh = new THREE.Mesh(new THREE.SphereGeometry(1.15, 12, 8), new THREE.MeshStandardMaterial({ color: selected ? '#eea536' : '#159e91', wireframe: true })); group.add(mesh);
      const pickTargets: THREE.Object3D[] = [mesh];
      if (editMode) { const handle = new THREE.Mesh(new THREE.SphereGeometry(5, 8, 6), new THREE.MeshBasicMaterial({ visible: false })); handle.userData.dragTarget = group; group.add(handle); pickTargets.unshift(handle); }
      group.pickTargets = pickTargets; group.dragTarget = group; return group;
    },
    updateGeometry: group => {
      const hasHandle = group.children.length > 1;
      if (editMode && !hasHandle) { const handle = new THREE.Mesh(new THREE.SphereGeometry(5, 8, 6), new THREE.MeshBasicMaterial({ visible: false })); handle.userData.dragTarget = group; group.add(handle); group.pickTargets.unshift(handle); }
      if (!editMode && hasHandle) { const handle = group.children[1]; group.remove(handle); disposeSceneResources(handle); group.pickTargets = group.pickTargets.filter(target => target !== handle); }
      const handle = group.children[1]; if (editMode && handle) handle.position.set(0, 0, 0);
      group.geometryKey = geometryKey;
    },
    updateTransform: group => { group.position.set(item.x, item.z, -item.y); const handle = group.children[1]; if (handle) handle.position.set(0, 0, 0); },
    updateMaterial: group => { ((group.children[0] as THREE.Mesh).material as THREE.MeshStandardMaterial).color.set(selected ? '#eea536' : '#159e91'); group.materialKey = materialKey; },
    dispose: group => disposeSceneResources(group),
  };
}

function updateBaseScene(runtime: Runtime, width: number, height: number): void {
  const scale = Math.max(width, height); const center = toThree({ x: width / 2, y: height / 2, z: 0 });
  const ground = runtime.scene.getObjectByName('scene-ground') as THREE.Mesh;
  if (ground.userData.width !== width || ground.userData.height !== height) {
    const old = ground.geometry; ground.geometry = new THREE.PlaneGeometry(width, height); old.dispose();
    ground.userData.width = width; ground.userData.height = height;
  }
  ground.position.set(center.x, -0.15, center.z);
  const grid = runtime.scene.getObjectByName('scene-grid') as THREE.GridHelper; grid.position.set(center.x, -0.1, center.z);
  if (grid.userData.scale !== scale) {
    const replacement = new THREE.GridHelper(scale, Math.max(2, Math.round(scale / 20)), '#9aadb5', '#c3cfd3');
    const old = grid.geometry; grid.geometry = replacement.geometry; old.dispose();
    if (Array.isArray(replacement.material)) replacement.material.forEach(material => material.dispose()); else replacement.material.dispose();
    grid.userData.scale = scale;
  }
  const bounds = runtime.scene.getObjectByName('scene-bounds') as THREE.LineSegments;
  const oldBounds = bounds.geometry; bounds.geometry = edgesFromBoxGeometry(new THREE.BoxGeometry(width, 0.1, height)); oldBounds.dispose(); bounds.position.set(center.x, 0, center.z);
  runtime.scene.getObjectByName('scene-sun')?.position.set(scale * 0.3, scale, scale * 0.4);
  for (const name of ['scene-axis-x', 'scene-axis-y', 'scene-axis-z']) (runtime.scene.getObjectByName(name) as THREE.ArrowHelper | undefined)?.setLength(Math.max(10, scale * 0.08), Math.max(10, scale * 0.08) * 0.18, Math.max(10, scale * 0.08) * 0.1);
  const target = cameraTarget(width, height); runtime.controls.target.set(target.x, target.y, target.z);
  runtime.controls.update();
}

function makeHeatmap(result: SimulationResult, metric: Props['metric']): THREE.Points {
  const positions = new Float32Array(result.points.length * 3), colors = new Float32Array(result.points.length * 3);
  const [min, max] = metric === 'coverageClass' ? [0, 1] : ranges[metric];
  result.points.forEach((point, index) => {
    const p = toThree({ x: point.xM, y: point.yM, z: point.zM + 0.06 });
    const value = metric === 'coverageClass' ? null : point[metric];
    const color = metric === 'coverageClass' ? diagnosticColor(point.coverageClass)
      : !point.valid ? '#9ca3af' : value === null ? '#e5e7eb' : interpolateHeatColor((value - min) / (max - min));
    const c = new THREE.Color(color); positions.set([p.x, p.y, p.z], index * 3); colors.set([c.r, c.g, c.b], index * 3);
  });
  const geometry = new THREE.BufferGeometry(); geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3)); geometry.setAttribute('color', new THREE.BufferAttribute(colors, 3));
  return new THREE.Points(geometry, new THREE.PointsMaterial({ size: Math.max(1.5, result.grid.stepM * 0.82), vertexColors: true, sizeAttenuation: false, opacity: 0.82, transparent: true, depthWrite: false }));
}

export function SceneView(props: Props) {
  const host = useRef<HTMLDivElement>(null);
  const latest = useRef(props); latest.current = props;
  const runtimeRef = useRef<Runtime | null>(null);
  const cameraBoundary = useRef<{ projectKey: string; width: number; height: number; revision: number; topView: boolean } | null>(null);

  useEffect(() => {
    const element = host.current; if (!element) return;
    let renderer: THREE.WebGLRenderer;
    try { renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false }); }
    catch {
      element.replaceChildren();
      const warning = document.createElement('div'); warning.className = 'webgl-warning'; warning.textContent = '当前浏览器无法启用 WebGL。请更新显卡驱动或使用支持 WebGL 的浏览器。'; warning.setAttribute('role', 'status');
      element.append(warning); return;
    }
    const first = latest.current; const width = first.project.scene.widthM, height = first.project.scene.heightM, scale = Math.max(width, height);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2)); renderer.setSize(element.clientWidth, element.clientHeight); renderer.setClearColor('#edf2f6'); renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.domElement.tabIndex = 0; renderer.domElement.setAttribute('aria-label', '三维园区画布。编辑模式下拖动对象更改位置；方向键旋转视角，滚轮缩放。'); element.replaceChildren(renderer.domElement);
    const scene = new THREE.Scene(); scene.background = new THREE.Color('#edf2f6');
    const camera = new THREE.PerspectiveCamera(42, Math.max(1, element.clientWidth) / Math.max(1, element.clientHeight), 0.1, 15000);
    const target = cameraTarget(width, height); const distance = scale * 1.45;
    camera.position.set(target.x + distance * 0.72, distance * 0.82, target.z + distance * 0.92);
    const controls = new OrbitControls(camera, renderer.domElement); controls.target.set(target.x, target.y, target.z); controls.enableDamping = true; controls.listenToKeyEvents(renderer.domElement);
    scene.add(new THREE.HemisphereLight('#ffffff', '#718095', 2));
    const sun = new THREE.DirectionalLight('#ffffff', 2.4); sun.name = 'scene-sun'; sun.position.set(scale * 0.3, scale, scale * 0.4); scene.add(sun);
    const ground = new THREE.Mesh(new THREE.PlaneGeometry(width, height), new THREE.MeshStandardMaterial({ color: '#dce7e6', roughness: 1 })); ground.name = 'scene-ground'; ground.userData.width = width; ground.userData.height = height; ground.rotation.x = -Math.PI / 2; scene.add(ground);
    const grid = new THREE.GridHelper(scale, Math.max(2, Math.round(scale / 20)), '#9aadb5', '#c3cfd3'); grid.name = 'scene-grid'; grid.userData.scale = scale; scene.add(grid);
    const bounds = new THREE.LineSegments(edgesFromBoxGeometry(new THREE.BoxGeometry(width, 0.1, height)), new THREE.LineBasicMaterial({ color: '#536b78' })); bounds.name = 'scene-bounds'; scene.add(bounds);
    const axisOrigin = new THREE.Vector3(0, 0.25, 0), axisLength = Math.max(10, scale * 0.08);
    const axes = [new THREE.ArrowHelper(new THREE.Vector3(1, 0, 0), axisOrigin, axisLength, '#c65c4c', axisLength * 0.18, axisLength * 0.1), new THREE.ArrowHelper(new THREE.Vector3(0, 0, -1), axisOrigin, axisLength, '#328b82', axisLength * 0.18, axisLength * 0.1), new THREE.ArrowHelper(new THREE.Vector3(0, 1, 0), axisOrigin, axisLength, '#5575b4', axisLength * 0.18, axisLength * 0.1)];
    axes.forEach((axis, index) => { axis.name = ['scene-axis-x', 'scene-axis-y', 'scene-axis-z'][index]; scene.add(axis); });
    const raycaster = new THREE.Raycaster(); const pointer = new THREE.Vector2();
    raycaster.params.Points = { threshold: Math.max(1.5, first.result?.grid.stepM ?? 5) };
    const runtime: Runtime = { renderer, scene, camera, controls, raycaster, entities: new Map(), heatmap: null, heatmapKey: null, drag: null, projectKey: projectSessionKey(first) }; runtimeRef.current = runtime; updateBaseScene(runtime, width, height);
    const visiblePickTargets = () => [...runtime.entities.values()].flatMap(record => record.entity.pickTargets).filter(target => target.visible && target.parent?.visible);
    const setPointer = (event: MouseEvent | PointerEvent) => { const rect = renderer.domElement.getBoundingClientRect(); pointer.set((event.clientX - rect.left) / rect.width * 2 - 1, -((event.clientY - rect.top) / rect.height) * 2 + 1); raycaster.setFromCamera(pointer, camera); };
    const click = (event: MouseEvent) => {
      const current = latest.current; setPointer(event); const hit = nearestSceneIntersection(raycaster.intersectObjects([...visiblePickTargets(), ...(runtime.heatmap ? [runtime.heatmap] : [])], true));
      if (hit?.object instanceof THREE.Points && current.result && current.layers.heatmap && hit.index != null) { const point = current.result.points[hit.index]; if (point) current.onProbe(point); }
      else { const target = hit?.object; const owning = target && [...runtime.entities.entries()].find(([, record]) => record.entity === target || record.entity.getObjectById(target.id)); if (owning) { const [key] = owning; const separator = key.indexOf(':'); current.onSelect(key.slice(0, separator) as ObjectKind, key.slice(separator + 1)); } }
    };
    let dragPlane = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);
    const pointerDown = (event: PointerEvent) => {
      const current = latest.current; if (!current.editMode || event.button !== 0) return; setPointer(event);
      const hit = raycaster.intersectObjects(visiblePickTargets(), true).find(item => { const key = [...runtime.entities.keys()].find(candidate => item.object === runtime.entities.get(candidate)?.entity || runtime.entities.get(candidate)?.entity.getObjectById(item.object.id)); return Boolean(key); });
      if (!hit) return;
      const found = [...runtime.entities.entries()].find(([, record]) => record.entity === hit.object || record.entity.getObjectById(hit.object.id)); if (!found) return;
      const [key, record] = found; const split = key.indexOf(':'); runtime.drag = { entity: record.entity, kind: key.slice(0, split) as ObjectKind, id: key.slice(split + 1), original: record.entity.position.clone(), pointerId: event.pointerId, projectKey: projectSessionKey(latest.current) };
      renderer.domElement.setPointerCapture(event.pointerId); controls.enabled = false; controls.enableRotate = false; event.preventDefault();
    };
    const pointerMove = (event: PointerEvent) => { const drag = runtime.drag; if (!drag || drag.pointerId !== event.pointerId) return; setPointer(event); const point = new THREE.Vector3(); if (raycaster.ray.intersectPlane(dragPlane, point)) { drag.entity.position.x = point.x; drag.entity.position.z = point.z; } };
    const finishDrag = (event: PointerEvent, commit: boolean) => {
      const drag = runtime.drag; if (!drag || drag.pointerId !== event.pointerId) return;
      const current = latest.current; const key = objectKey(drag.kind, drag.id); const currentEntity = runtime.entities.get(key)?.entity;
      const layerVisible = current.layers[drag.kind];
      const valid = isDragSessionCurrent({ dragSession: drag.projectKey, currentSession: projectSessionKey(current), draggedEntity: drag.entity, currentEntity, editMode: current.editMode, visible: layerVisible });
      runtime.drag = null; controls.enabled = true; controls.enableRotate = !current.editMode;
      if (!commit || !valid) { drag.entity.position.copy(drag.original); return; }
      const business = fromThree({ x: drag.entity.position.x, y: 0, z: drag.entity.position.z });
      if (!latest.current.onMove(drag.kind, drag.id, business.x, business.y)) drag.entity.position.copy(drag.original); else latest.current.onSelect(drag.kind, drag.id);
    };
    const pointerUp = (event: PointerEvent) => finishDrag(event, true); const pointerCancel = (event: PointerEvent) => finishDrag(event, false);
    renderer.domElement.addEventListener('dblclick', click); renderer.domElement.addEventListener('pointerdown', pointerDown); renderer.domElement.addEventListener('pointermove', pointerMove); renderer.domElement.addEventListener('pointerup', pointerUp); renderer.domElement.addEventListener('pointercancel', pointerCancel);
    const scaleLine = element.parentElement?.querySelector<HTMLElement>('.scale-meterline'); const scaleLabel = element.parentElement?.querySelector<HTMLElement>('.scale-label'); const northArrow = element.parentElement?.querySelector<HTMLElement>('.north-arrow');
    let frame = 0; const render = () => {
      frame = requestAnimationFrame(render); controls.update(); renderer.render(scene, camera); camera.updateMatrixWorld();
      if (scaleLine && scaleLabel) { const scaleMeters = scaleReferenceMeters(latest.current.project.scene.widthM, latest.current.project.scene.heightM); const right = new THREE.Vector3().setFromMatrixColumn(camera.matrixWorld, 0).normalize(); const start = controls.target.clone().project(camera); const end = controls.target.clone().addScaledVector(right, scaleMeters).project(camera); const pixels = Math.hypot((end.x - start.x) * renderer.domElement.clientWidth / 2, (end.y - start.y) * renderer.domElement.clientHeight / 2); scaleLine.style.width = `${Math.max(1, pixels)}px`; scaleLabel.textContent = `${scaleMeters} m`; }
      if (northArrow) { const start = controls.target.clone().project(camera); const end = controls.target.clone().add(new THREE.Vector3(0, 0, -1)).project(camera); const dx = (end.x - start.x) * renderer.domElement.clientWidth, dy = -(end.y - start.y) * renderer.domElement.clientHeight; northArrow.style.transform = `rotate(${Math.atan2(dy, dx) * 180 / Math.PI + 90}deg)`; }
      renderer.domElement.dataset.cameraTarget = `${controls.target.x},${controls.target.y},${controls.target.z}`;
      renderer.domElement.dataset.cameraPosition = `${camera.position.x},${camera.position.y},${camera.position.z}`;
    }; render();
    const observer = new ResizeObserver(() => { camera.aspect = Math.max(1, element.clientWidth) / Math.max(1, element.clientHeight); camera.updateProjectionMatrix(); renderer.setSize(element.clientWidth, element.clientHeight); }); observer.observe(element);
    return () => {
      cancelAnimationFrame(frame); observer.disconnect(); renderer.domElement.removeEventListener('dblclick', click); renderer.domElement.removeEventListener('pointerdown', pointerDown); renderer.domElement.removeEventListener('pointermove', pointerMove); renderer.domElement.removeEventListener('pointerup', pointerUp); renderer.domElement.removeEventListener('pointercancel', pointerCancel); controls.stopListenToKeyEvents(); controls.dispose();
      disposeSceneResources(scene); runtimeRef.current = null; renderer.forceContextLoss(); renderer.dispose(); renderer.domElement.remove();
    };
  }, []);

  useEffect(() => {
    const runtime = runtimeRef.current; if (!runtime) return;
    const current = latest.current;
    runtime.raycaster.params.Points = { threshold: Math.max(1.5, current.result?.grid.stepM ?? 5) };
    const currentProjectKey = projectSessionKey(current);
    const desired: SceneObjectSpec<Entity>[] = [];
    if (current.layers.building) for (const item of current.project.scene.buildings) desired.push(buildingSpec(item, current.selected?.kind === 'building' && current.selected.id === item.id));
    if (current.layers.station) for (const item of current.project.scene.stations) desired.push(stationSpec(item, current.selected?.kind === 'station' && current.selected.id === item.id, current.editMode));
    if (current.layers.candidate) for (const item of current.project.scene.candidates) desired.push(candidateSpec(item, current.selected?.kind === 'candidate' && current.selected.id === item.id, current.editMode));
    const next = syncSceneObjects(runtime.entities, desired);
    if (runtime.drag && (runtime.drag.projectKey !== currentProjectKey || !current.editMode || next.get(objectKey(runtime.drag.kind, runtime.drag.id))?.entity !== runtime.drag.entity)) cancelRuntimeDrag(runtime, runtime.renderer, current.editMode);
    for (const [key, record] of runtime.entities) if (!next.has(key)) runtime.scene.remove(record.entity);
    for (const spec of desired) {
      const record = next.get(spec.key)!; if (!record.entity.parent) runtime.scene.add(record.entity);
      const before = runtime.entities.get(spec.key); if (!before || before.transformKey !== spec.transformKey) spec.updateTransform(record.entity);
    }
    runtime.entities = next;
    runtime.projectKey = currentProjectKey;
    const result = current.layers.heatmap ? current.result : null;
    const heatmapKey: Runtime['heatmapKey'] = result ? { result, metric: current.metric } : null;
    if (runtime.heatmapKey?.result !== result || runtime.heatmapKey?.metric !== current.metric) {
      if (runtime.heatmap) { runtime.scene.remove(runtime.heatmap); disposeSceneResources(runtime.heatmap); }
      runtime.heatmap = result ? makeHeatmap(result, current.metric) : null; runtime.heatmapKey = heatmapKey;
      if (runtime.heatmap) runtime.scene.add(runtime.heatmap);
      runtime.heatmap && (runtime.heatmap.raycast = THREE.Points.prototype.raycast);
    }
    runtime.renderer.domElement.dataset.pickableEntityCount = String([...runtime.entities.values()].reduce((sum, record) => sum + record.entity.pickTargets.length, 0));
  }, [props.project, props.projectKey, props.result, props.metric, props.selected, props.layers, props.editMode]);

  useEffect(() => {
    const runtime = runtimeRef.current; if (!runtime) return;
    const props = latest.current; const key = props.projectKey ?? props.project.id ?? props.project.createdAt;
    const previous = cameraBoundary.current; const changed = !previous || previous.projectKey !== key || previous.width !== props.project.scene.widthM || previous.height !== props.project.scene.heightM || previous.revision !== props.cameraRevision || previous.topView !== props.topView;
    if (!changed) return;
    const boundaryChanged = !previous || previous.projectKey !== key || previous.width !== props.project.scene.widthM || previous.height !== props.project.scene.heightM;
    if (previous && boundaryChanged) updateBaseScene(runtime, props.project.scene.widthM, props.project.scene.heightM);
    const target = cameraTarget(props.project.scene.widthM, props.project.scene.heightM); const distance = Math.max(props.project.scene.widthM, props.project.scene.heightM) * 1.45;
    runtime.controls.target.set(target.x, target.y, target.z); runtime.camera.position.set(target.x + (props.topView ? 0 : distance * 0.72), props.topView ? distance : distance * 0.82, target.z + (props.topView ? 0.001 : distance * 0.92)); runtime.controls.update();
    cameraBoundary.current = { projectKey: key, width: props.project.scene.widthM, height: props.project.scene.heightM, revision: props.cameraRevision, topView: props.topView };
  }, [props.projectKey, props.project.id, props.project.scene.widthM, props.project.scene.heightM, props.cameraRevision, props.topView]);

  return <div className="scene-host" ref={host} aria-label="三维园区场景，可拖动旋转、右键平移、滚轮缩放；双击对象选择" role="region" />;
}
