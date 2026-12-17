import { useEffect, useRef } from 'react';

type Props = {
  transitionOpen: boolean;
  transitionBusy: boolean;
  transitionError: string;
  onSaveAndContinue: () => void;
  onDiscardAndContinue: () => void;
  onCancelTransition: () => void;
  recoveryOpen: boolean;
  recoveryMessage: string;
  recoveryOldRevision: boolean;
  canRestore: boolean;
  onRestoreDraft: () => void;
  onExportDraft: () => void;
  onDismissRecovery: () => void;
};

export function EditorDialogs(props: Props) {
  const transitionRef = useRef<HTMLDialogElement>(null);
  const recoveryRef = useRef<HTMLDialogElement>(null);
  useEffect(() => { const dialog = transitionRef.current; if (!dialog) return; if (props.transitionOpen && !dialog.open) dialog.showModal(); else if (!props.transitionOpen && dialog.open) dialog.close(); }, [props.transitionOpen]);
  useEffect(() => { const dialog = recoveryRef.current; if (!dialog) return; if (props.recoveryOpen && !dialog.open) dialog.showModal(); else if (!props.recoveryOpen && dialog.open) dialog.close(); }, [props.recoveryOpen]);
  return <>
    <dialog ref={transitionRef} aria-labelledby="editor-transition-title" aria-describedby="editor-transition-description" onCancel={event => { event.preventDefault(); props.onCancelTransition(); }}>
      <h2 id="editor-transition-title">未保存的更改</h2>
      <p id="editor-transition-description">当前工程有未保存内容或字段草稿。选择如何处理后继续。</p>
      {props.transitionError && <p role="alert" aria-live="assertive">{props.transitionError}</p>}
      <div className="dialog-actions">
        <button type="button" onClick={props.onSaveAndContinue} disabled={props.transitionBusy}>保存并继续</button>
        <button type="button" onClick={props.onDiscardAndContinue} disabled={props.transitionBusy}>放弃并继续</button>
        <button type="button" onClick={props.onCancelTransition} disabled={props.transitionBusy}>取消</button>
      </div>
    </dialog>
    <dialog ref={recoveryRef} aria-labelledby="editor-recovery-title" aria-describedby="editor-recovery-description" onCancel={event => { event.preventDefault(); props.onDismissRecovery(); }}>
      <h2 id="editor-recovery-title">发现本地草稿</h2>
      <p id="editor-recovery-description" role={props.recoveryMessage ? 'alert' : undefined}>{props.recoveryMessage || (props.recoveryOldRevision ? '草稿来自较旧修订。恢复会作为新工程打开，避免覆盖服务器版本。' : '可以恢复上次编辑，或导出草稿 JSON。')}</p>
      <div className="dialog-actions">
        {props.canRestore && <button type="button" onClick={props.onRestoreDraft}>恢复草稿</button>}
        <button type="button" onClick={props.onExportDraft}>导出草稿 JSON</button>
        <button type="button" onClick={props.onDismissRecovery}>关闭</button>
      </div>
    </dialog>
  </>;
}
