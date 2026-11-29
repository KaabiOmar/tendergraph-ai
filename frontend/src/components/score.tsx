import type { MatchScore } from "@/lib/api/client";
import { formatPct } from "@/lib/format";
import { SCORE_NOTICE } from "@/lib/labels";

const DIMENSIONS: { key: keyof Omit<MatchScore, "overall">; label: string }[] = [
  { key: "skills", label: "Adéquation au profil" },
  { key: "geography", label: "Géographie" },
  { key: "deadline_feasibility", label: "Faisabilité calendaire" },
  { key: "administrative", label: "Administratif" },
];

function Bar({ label, value, strong = false }: { label: string; value: number | null | undefined; strong?: boolean }) {
  const known = typeof value === "number";
  return (
    <div className="grid grid-cols-[minmax(7rem,9rem)_1fr_4.75rem] items-center gap-2 text-sm">
      <span className={strong ? "font-semibold text-slate-900" : "text-slate-700"}>{label}</span>
      {known ? (
        <div
          role="meter"
          aria-label={`${label} : pertinence ${formatPct(value)}`}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(value * 100)}
          className="h-2 overflow-hidden rounded-full bg-slate-200"
        >
          <div
            className={`h-full rounded-full ${strong ? "bg-indigo-600" : "bg-indigo-400"}`}
            style={{ width: `${Math.max(0, Math.min(1, value)) * 100}%` }}
          />
        </div>
      ) : (
        <div className="h-2 rounded-full border border-dashed border-amber-400 bg-amber-50" aria-hidden="true" />
      )}
      <span className={`text-right tabular-nums ${known ? "text-slate-900" : "text-amber-800"}`}>
        {known ? formatPct(value) : "À vérifier"}
      </span>
    </div>
  );
}

/** Score décomposé, présenté comme une pertinence relative — jamais comme une chance de gain. */
export function ScoreBreakdown({ score, compact = false }: { score: MatchScore; compact?: boolean }) {
  return (
    <div className="space-y-1.5">
      <Bar label="Pertinence globale" value={score.overall} strong />
      {DIMENSIONS.map((d) => (
        <Bar key={d.key} label={d.label} value={score[d.key]} />
      ))}
      {compact ? null : <ScoreNotice />}
    </div>
  );
}

export function ScoreNotice() {
  return <p className="pt-1 text-xs text-slate-500">{SCORE_NOTICE}</p>;
}

/** Version courte pour les listes : pastilles par dimension. */
export function ScoreInline({ score }: { score: MatchScore }) {
  const items: [string, string, number | null | undefined][] = [
    ["Adéq.", "Adéquation au profil", score.skills],
    ["Géo.", "Géographie", score.geography],
    ["Cal.", "Faisabilité calendaire", score.deadline_feasibility],
    ["Adm.", "Administratif", score.administrative],
  ];
  return (
    <div className="flex flex-col gap-1">
      <div className="flex items-center gap-2">
        <div className="h-2 w-24 overflow-hidden rounded-full bg-slate-200" aria-hidden="true">
          <div className="h-full rounded-full bg-indigo-600" style={{ width: `${score.overall * 100}%` }} />
        </div>
        <span className="text-sm font-semibold tabular-nums text-slate-900">
          <span className="sr-only">Pertinence globale : </span>
          {formatPct(score.overall)}
        </span>
      </div>
      <dl className="flex flex-wrap gap-x-2 text-xs text-slate-600">
        {items.map(([label, full, v]) => (
          <div key={label} className="flex gap-0.5">
            <dt>
              <abbr title={full} className="no-underline">
                {label}
              </abbr>
            </dt>
            <dd className={typeof v === "number" ? "tabular-nums" : "text-amber-800"}>
              {typeof v === "number" ? formatPct(v) : "À vérifier"}
            </dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
