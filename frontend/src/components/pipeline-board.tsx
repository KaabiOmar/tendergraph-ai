"use client";

import { useId, useState } from "react";
import { api, settle, type Opportunity, type OpportunityStatus, type Problem } from "@/lib/api/client";
import { formatDateTime, formatEur } from "@/lib/format";
import { PIPELINE_STATUSES, sourceLabel } from "@/lib/labels";
import { BTN_PRIMARY, BTN_SECONDARY } from "./actions";
import { ExternalLink, Missing, ProblemPanel } from "./ui";

const PAGE_SIZE = 50;

export function PipelineBoard({ initialItems, initialCursor }: { initialItems: Opportunity[]; initialCursor: string | null }) {
  const [items, setItems] = useState(initialItems);
  const [cursor, setCursor] = useState(initialCursor);
  const [loading, setLoading] = useState(false);
  const [problem, setProblem] = useState<Problem | null>(null);

  function replace(updated: Opportunity) {
    setItems((prev) => prev.map((o) => (o.id === updated.id ? updated : o)));
  }

  async function loadMore() {
    if (!cursor) return;
    setLoading(true);
    setProblem(null);
    const res = await settle(api.GET("/api/v1/opportunities", { params: { query: { limit: PAGE_SIZE, cursor } } }));
    setLoading(false);
    if (!res.ok) return setProblem(res.problem);
    setItems((prev) => {
      const seen = new Set(prev.map((o) => o.id));
      return [...prev, ...res.data.items.filter((o) => !seen.has(o.id))];
    });
    setCursor(res.data.next_cursor ?? null);
  }

  if (items.length === 0) {
    return (
      <p className="rounded-lg border border-dashed border-slate-300 bg-white p-6 text-center text-sm text-slate-600">
        Aucun marché suivi. Suivez une opportunité depuis la liste des recommandations ou sa page d&apos;analyse.
      </p>
    );
  }

  return (
    <div className="space-y-6">
      <nav aria-label="Statuts des marchés suivis" className="flex flex-wrap gap-2 text-sm">
        {PIPELINE_STATUSES.map((s) => {
          const n = items.filter((o) => o.status === s.value).length;
          return (
            <a key={s.value} href={`#statut-${s.value}`} className={`rounded-full px-2.5 py-1 ring-1 ring-inset ${n ? "bg-indigo-50 text-indigo-900 ring-indigo-200" : "bg-white text-slate-500 ring-slate-200"}`}>
              {s.label} <span className="tabular-nums font-semibold">{n}</span>
            </a>
          );
        })}
      </nav>
      {PIPELINE_STATUSES.map((s) => {
        const group = items.filter((o) => o.status === s.value);
        if (group.length === 0) return null;
        return (
          <section key={s.value} id={`statut-${s.value}`} aria-labelledby={`h-${s.value}`} className="scroll-mt-20">
            <h2 id={`h-${s.value}`} className="mb-2 text-sm font-semibold uppercase tracking-wide text-slate-600">
              {s.label} ({group.length})
            </h2>
            <ul className="grid gap-3 lg:grid-cols-2">
              {group.map((o) => (
                <OpportunityCard key={o.id} opportunity={o} onUpdated={replace} />
              ))}
            </ul>
          </section>
        );
      })}
      {problem ? <ProblemPanel problem={problem} context="Chargement des marchés suivis" /> : null}
      {cursor ? (
        <div className="flex justify-center">
          <button type="button" className={BTN_SECONDARY} onClick={loadMore} disabled={loading}>
            {loading ? "Chargement…" : "Charger plus"}
          </button>
        </div>
      ) : null}
    </div>
  );
}

function OpportunityCard({ opportunity: o, onUpdated }: { opportunity: Opportunity; onUpdated: (o: Opportunity) => void }) {
  const ids = useId();
  const [notes, setNotes] = useState(o.notes ?? "");
  const [pending, setPending] = useState<"status" | "notes" | null>(null);
  const [problem, setProblem] = useState<Problem | null>(null);
  const [savedMsg, setSavedMsg] = useState("");
  const t = o.tender;

  async function patch(body: { status?: OpportunityStatus; notes?: string | null }, kind: "status" | "notes") {
    setPending(kind);
    setProblem(null);
    setSavedMsg("");
    const res = await settle(api.PATCH("/api/v1/opportunities/{saved_id}", { params: { path: { saved_id: o.id } }, body }));
    setPending(null);
    if (!res.ok) return setProblem(res.problem);
    setSavedMsg(kind === "notes" ? "Notes enregistrées." : "Statut mis à jour.");
    onUpdated(res.data);
  }

  const notesDirty = notes !== (o.notes ?? "");

  return (
    <li className="space-y-3 rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
      <div className="space-y-1">
        <h3 className="font-semibold leading-snug text-slate-900">{t.title}</h3>
        <p className="text-sm text-slate-700">{t.buyer_name ?? <Missing>Acheteur non renseigné</Missing>}</p>
        <dl className="grid grid-cols-2 gap-x-4 text-sm sm:grid-cols-3">
          <div>
            <dt className="text-xs text-slate-500">Date limite</dt>
            <dd>{t.deadline_at ? formatDateTime(t.deadline_at) : <Missing />}</dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500">Montant estimé</dt>
            <dd>{t.estimated_amount_eur != null ? formatEur(t.estimated_amount_eur) : <Missing />}</dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500">Département(s)</dt>
            <dd>{t.departments.length ? t.departments.join(", ") : <Missing />}</dd>
          </div>
        </dl>
        <p className="text-xs text-slate-500">
          Ajouté le {formatDateTime(o.created_at)} · modifié le {formatDateTime(o.updated_at)}
        </p>
        {t.official_url ? <ExternalLink href={t.official_url} className="text-sm">Voir l&apos;avis officiel ({sourceLabel(t.source)})</ExternalLink> : null}
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor={`${ids}-status`} className="text-xs font-medium text-slate-700">Statut</label>
        <select
          id={`${ids}-status`}
          value={o.status}
          disabled={pending !== null}
          onChange={(e) => patch({ status: e.target.value as OpportunityStatus }, "status")}
          className="rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm"
        >
          {PIPELINE_STATUSES.map((s) => (
            <option key={s.value} value={s.value}>{s.label}</option>
          ))}
        </select>
      </div>
      <form
        className="flex flex-col gap-1"
        onSubmit={(e) => {
          e.preventDefault();
          void patch({ notes: notes.trim() === "" ? null : notes }, "notes");
        }}
      >
        <label htmlFor={`${ids}-notes`} className="text-xs font-medium text-slate-700">Notes</label>
        <textarea id={`${ids}-notes`} value={notes} maxLength={5000} rows={3} onChange={(e) => setNotes(e.target.value)} className="rounded-md border border-slate-300 px-2 py-1.5 text-sm" />
        <div className="flex items-center gap-3">
          <button type="submit" className={BTN_PRIMARY} disabled={!notesDirty || pending !== null}>
            {pending === "notes" ? "Enregistrement…" : "Enregistrer les notes"}
          </button>
          <span role="status" aria-live="polite" className="text-xs text-slate-600">{savedMsg}</span>
        </div>
      </form>
      {problem ? <ProblemPanel problem={problem} context="Mise à jour impossible" /> : null}
    </li>
  );
}
