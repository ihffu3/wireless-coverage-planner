import { createContext, useContext, useEffect, useId, useRef, useState } from 'react';
import { isFiniteWithinRange } from './validation';

export type DraftRegistry = { revision: number; get: (scope: string, field: string) => { raw: string; valid: boolean } | undefined; set: (scope: string, field: string, raw: string, valid: boolean) => void; clear: (scope: string, field: string) => void };
export const DraftValidity = createContext<DraftRegistry>({ revision: 0, get: () => undefined, set: () => {}, clear: () => {} });

export function NumberField({ label, unit, value, min, max, step, scope = 'project', fieldPath = label, onChange }: { label: string; unit: string; value: number; min: number; max: number; step: number; scope?: string; fieldPath?: string; onChange: (value: number) => void }) {
  const drafts = useContext(DraftValidity); const id = useId();
  const [text, setText] = useState(() => drafts.get(scope, fieldPath)?.raw ?? String(value)); const [focused, setFocused] = useState(false);
  const focusValue = useRef(value);
  const number = Number(text); const invalid = text === '' || !isFiniteWithinRange(number, min, max);
  useEffect(() => { if (!focused) setText(drafts.get(scope, fieldPath)?.raw ?? String(value)); }, [value, focused, drafts, scope, fieldPath]);
  const errorId = `${id}-error`;
  return <label className="number-field" htmlFor={id}><span>{label}</span><div className={invalid ? 'number-control invalid' : 'number-control'}><input id={id} aria-label={`${label}（${unit}）`} aria-invalid={invalid} aria-describedby={invalid ? errorId : undefined} type="number" value={text} min={min} max={max} step={step} onFocus={() => { focusValue.current = value; setFocused(true); }} onChange={e => { setText(e.target.value); drafts.set(scope, fieldPath, e.target.value, !(e.target.value === '' || !isFiniteWithinRange(e.target.valueAsNumber, min, max))); }} onBlur={() => { setFocused(false); if (!invalid) { drafts.clear(scope, fieldPath); if (number !== focusValue.current) onChange(number); } else drafts.set(scope, fieldPath, text, false); }}/><span>{unit}</span></div>{invalid && <small id={errorId} className="field-error">范围 {min}–{max} {unit}</small>}</label>;
}
