import type { ReactNode } from "react";

export type HighlightRange = { start: number; end: number; kind: "passage" | "term"; label?: string };

/**
 * Affiche `text` tel quel en surlignant les plages [start, end[ fournies par l'API.
 * Les plages qui se chevauchent sont découpées aux frontières : un segment peut être
 * à la fois un passage cité et un terme commun.
 */
export function HighlightedText({ text, ranges }: { text: string; ranges: HighlightRange[] }) {
  const valid = ranges.filter((r) => r.start >= 0 && r.end <= text.length && r.start < r.end);
  const cuts = new Set<number>([0, text.length]);
  for (const r of valid) {
    cuts.add(r.start);
    cuts.add(r.end);
  }
  const points = [...cuts].sort((a, b) => a - b);
  const out: ReactNode[] = [];
  for (let i = 0; i < points.length - 1; i++) {
    const a = points[i];
    const b = points[i + 1];
    const segment = text.slice(a, b);
    const covering = valid.filter((r) => r.start <= a && r.end >= b);
    const inPassage = covering.some((r) => r.kind === "passage");
    const inTerm = covering.some((r) => r.kind === "term");
    if (!inPassage && !inTerm) {
      out.push(segment);
      continue;
    }
    const cls = [
      inPassage ? "bg-amber-100 text-slate-900" : "bg-transparent text-inherit",
      inTerm ? "font-semibold underline decoration-sky-600 decoration-2 underline-offset-2" : "",
    ].join(" ");
    const title = covering.map((r) => r.label).filter(Boolean).join(" · ") || undefined;
    out.push(
      <mark key={a} className={cls} title={title}>
        {segment}
      </mark>,
    );
  }
  return <>{out}</>;
}
