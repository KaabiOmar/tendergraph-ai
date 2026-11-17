import type { ReactNode } from "react";
import type { Problem } from "@/lib/api/client";

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <section className={`rounded-lg border border-slate-200 bg-white p-4 shadow-sm ${className}`}>{children}</section>;
}

export function CardTitle({ children, as: Tag = "h2" }: { children: ReactNode; as?: "h2" | "h3" }) {
  return <Tag className="mb-3 text-base font-semibold text-slate-900">{children}</Tag>;
}

export function PageHeader({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <header className="mb-6">
      <h1 className="text-2xl font-semibold tracking-tight text-slate-900">{title}</h1>
      {children ? <div className="mt-1 text-sm text-slate-600">{children}</div> : null}
    </header>
  );
}

type Tone = "neutral" | "info" | "success" | "warning" | "danger";
const TONES: Record<Tone, string> = {
  neutral: "bg-slate-100 text-slate-700 ring-slate-200",
  info: "bg-sky-50 text-sky-800 ring-sky-200",
  success: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  warning: "bg-amber-50 text-amber-900 ring-amber-200",
  danger: "bg-rose-50 text-rose-800 ring-rose-200",
};

export function Badge({ children, tone = "neutral" }: { children: ReactNode; tone?: Tone }) {
  return (
    <span className={`inline-flex items-center rounded px-1.5 py-0.5 text-xs font-medium ring-1 ring-inset ${TONES[tone]}`}>
      {children}
    </span>
  );
}

export function ExternalLink({ href, children, className = "" }: { href: string; children: ReactNode; className?: string }) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className={`font-medium text-indigo-700 underline decoration-indigo-300 underline-offset-2 hover:text-indigo-900 ${className}`}
    >
      {children}
      <span className="sr-only"> (nouvel onglet)</span>
      <span aria-hidden="true"> ↗</span>
    </a>
  );
}

export function Missing({ children = "Non renseigné" }: { children?: ReactNode }) {
  return <span className="italic text-slate-500">{children}</span>;
}

export function ProblemPanel({ problem, context }: { problem: Problem; context?: string }) {
  return (
    <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-900">
      <p className="font-semibold">
        {context ? `${context} — ` : ""}
        {problem.title}
        {problem.status ? ` (HTTP ${problem.status})` : ""}
      </p>
      {problem.detail ? <p className="mt-1">{problem.detail}</p> : null}
      {problem.request_id ? (
        <p className="mt-2 font-mono text-xs text-rose-800">request_id : {problem.request_id}</p>
      ) : null}
    </div>
  );
}

export function Skeleton({ lines = 4, label = "Chargement…" }: { lines?: number; label?: string }) {
  return (
    <div role="status" aria-live="polite" className="space-y-3">
      <span className="sr-only">{label}</span>
      {Array.from({ length: lines }, (_, i) => (
        <div key={i} className="h-16 animate-pulse rounded-lg bg-slate-200/70" />
      ))}
    </div>
  );
}
