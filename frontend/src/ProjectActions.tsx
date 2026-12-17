import { useRef, useState } from 'react';
import { api } from './api';
import type { Project } from './types';

type Props = { project: Project; disabled?: boolean; onSave: () => void; onCopy: () => void; onImport: (file: File) => void; onError: (message: string) => void };

export function ProjectActions({ project, disabled = false, onSave, onCopy, onImport, onError }: Props) {
  const fileInput = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const exportProject = async () => {
    if (!project.id) { onError('请先保存项目，再导出 JSON'); return; }
    setBusy(true);
    try {
      const data = await api.exportProject(project.id);
      const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json;charset=utf-8' }));
      const link = document.createElement('a'); link.href = url; link.download = `${project.name.replace(/[\\/:*?"<>|]/g, '_')}.json`; link.click(); URL.revokeObjectURL(url);
    } catch (error) { onError(error instanceof Error ? error.message : '导出项目失败'); }
    finally { setBusy(false); }
  };
  const importFile = (file?: File) => { if (!file) return; if (file.size > 2 * 1024 * 1024) { onError('项目 JSON 文件不得超过 2 MiB'); if (fileInput.current) fileInput.current.value = ''; return; } onImport(file); if (fileInput.current) fileInput.current.value = ''; };
  return <div className="top-actions project-actions">
    <button className="button secondary" onClick={onSave} disabled={busy || disabled}>保存</button>
    <button className="button secondary" onClick={onCopy} disabled={busy}>复制项目</button>
    <button className="button secondary" onClick={() => fileInput.current?.click()} disabled={busy}>导入 JSON</button>
    <button className="button secondary" onClick={() => void exportProject()} disabled={busy}>导出 JSON</button>
    <input ref={fileInput} className="visually-hidden" type="file" accept="application/json,.json" aria-label="选择要导入的项目 JSON" onChange={event => importFile(event.currentTarget.files?.[0])}/>
  </div>;
}
