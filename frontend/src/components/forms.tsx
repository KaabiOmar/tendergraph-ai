"use client";

import { useId, useState, type ReactNode } from "react";

export const INPUT =
  "block w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 shadow-sm placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 disabled:bg-slate-50";

export function Field({
  label,
  hint,
  required = false,
  children,
  htmlFor,
  badge,
}: {
  label: string;
  hint?: ReactNode;
  required?: boolean;
  children: ReactNode;
  htmlFor?: string;
  badge?: ReactNode;
}) {
  return (
    <div className="space-y-1">
      <label htmlFor={htmlFor} className="flex flex-wrap items-center gap-2 text-sm font-medium text-slate-800">
        <span>
          {label}
          {required ? <span className="text-rose-700"> *</span> : <span className="font-normal text-slate-500"> (facultatif)</span>}
        </span>
        {badge}
      </label>
      {children}
      {hint ? <p className="text-xs text-slate-600">{hint}</p> : null}
    </div>
  );
}

/** Saisie de plusieurs valeurs : Entrée ou virgule pour ajouter. */
export function TagInput({
  values,
  onChange,
  placeholder,
  suggestions,
  id,
  max = 50,
}: {
  values: string[];
  onChange: (v: string[]) => void;
  placeholder?: string;
  suggestions?: string[];
  id?: string;
  max?: number;
}) {
  const [draft, setDraft] = useState("");
  const listId = useId();
  function add(raw: string) {
    const v = raw.trim();
    if (!v || values.some((x) => x.toLowerCase() === v.toLowerCase()) || values.length >= max) return;
    onChange([...values, v]);
    setDraft("");
  }
  return (
    <div className="space-y-2">
      {values.length ? (
        <ul className="flex flex-wrap gap-1">
          {values.map((v) => (
            <li key={v} className="inline-flex items-center gap-1 rounded bg-indigo-50 px-2 py-0.5 text-xs text-indigo-900 ring-1 ring-indigo-200">
              {v}
              <button type="button" onClick={() => onChange(values.filter((x) => x !== v))} aria-label={`Retirer ${v}`} className="text-indigo-700 hover:text-rose-700">
                ×
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      <input
        id={id}
        className={INPUT}
        value={draft}
        list={suggestions ? listId : undefined}
        placeholder={placeholder ?? "Saisir puis Entrée"}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === ",") {
            e.preventDefault();
            add(draft);
          }
        }}
        onBlur={() => add(draft)}
      />
      {suggestions ? (
        <datalist id={listId}>
          {suggestions.map((s) => (
            <option key={s} value={s} />
          ))}
        </datalist>
      ) : null}
    </div>
  );
}

/** Oui / Non / Non renseigné : une absence de réponse n'est jamais un « non ». */
export function TriState({ value, onChange, name }: { value: boolean | null | undefined; onChange: (v: boolean | null) => void; name: string }) {
  const opts: [string, boolean | null][] = [
    ["Oui", true],
    ["Non", false],
    ["Non renseigné", null],
  ];
  return (
    <div role="radiogroup" className="flex flex-wrap gap-3 text-sm">
      {opts.map(([label, v]) => (
        <label key={label} className="inline-flex items-center gap-1">
          <input type="radio" name={name} checked={(value ?? null) === v} onChange={() => onChange(v)} />
          {label}
        </label>
      ))}
    </div>
  );
}

export function numberOrNull(raw: string): number | null {
  if (raw.trim() === "") return null;
  const n = Number(raw.replace(",", "."));
  return Number.isFinite(n) ? n : null;
}

export function textOrNull(raw: string): string | null {
  return raw.trim() === "" ? null : raw;
}
