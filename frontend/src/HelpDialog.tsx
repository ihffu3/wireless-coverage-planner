import { useEffect, useRef } from 'react';
import type { HelpDocument, HelpPage } from './types';

const pages: Array<{ id: HelpPage; label: string }> = [
  { id: 'user-guide', label: '用户指南' }, { id: 'model', label: '模型说明' },
  { id: 'limitations', label: '限制说明' }, { id: 'licenses', label: '第三方许可' }, { id: 'about', label: '关于' },
];

type Props = { open: boolean; page: HelpPage; helpDocument: HelpDocument | null; loading: boolean; error: string; onSelect: (page: HelpPage) => void; onClose: () => void; onRetry: () => void };

export function HelpDialog({ open, page, helpDocument, loading, error, onSelect, onClose, onRetry }: Props) {
  const dialog = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!open) return;
    const focusTimer = window.setTimeout(() => dialog.current?.focus(), 0);
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { event.preventDefault(); onClose(); return; }
      if (event.key !== 'Tab' || !dialog.current) return;
      const controls = [...dialog.current.querySelectorAll<HTMLElement>('button:not(:disabled), [href], input:not(:disabled), select:not(:disabled), [tabindex="0"]')];
      if (!controls.length) return;
      const first = controls[0], last = controls[controls.length - 1];
      if (document.activeElement === dialog.current || !dialog.current.contains(document.activeElement)) { event.preventDefault(); (event.shiftKey ? last : first).focus(); }
      else if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    };
    window.addEventListener('keydown', handleKey);
    return () => { window.clearTimeout(focusTimer); window.removeEventListener('keydown', handleKey); };
  }, [open, onClose]);
  if (!open) return null;
  return <div className="help-backdrop" role="presentation" onMouseDown={event => { if (event.target === event.currentTarget) onClose(); }}>
    <section className="help-dialog" role="dialog" aria-modal="true" aria-labelledby="help-dialog-title" tabIndex={-1} ref={dialog}>
      <header className="help-dialog__header"><div><span className="eyebrow">本机帮助资料</span><h2 id="help-dialog-title">帮助与说明</h2></div><button className="button secondary" aria-label="关闭帮助与说明" onClick={onClose}>关闭</button></header>
      <div className="help-dialog__body">
        <nav aria-label="帮助主题" className="help-dialog__topics">{pages.map(item => <button key={item.id} type="button" aria-pressed={page === item.id} className={page === item.id ? 'selected' : ''} onClick={() => onSelect(item.id)}>{item.label}</button>)}</nav>
        <article className="help-dialog__content" aria-live="polite" aria-busy={loading}>
          {loading ? <p role="status">正在读取本机资料…</p> : error ? <div className="help-dialog__error" role="alert"><span>{error}</span><button className="button secondary" onClick={onRetry}>重试</button></div> : helpDocument ? <><h3>{helpDocument.title}</h3><div className="help-dialog__versions">软件 {helpDocument.softwareVersion} · 模型 {helpDocument.modelVersion}</div><pre>{helpDocument.markdown}</pre></> : <p>选择一个帮助主题。</p>}
        </article>
      </div>
    </section>
  </div>;
}
