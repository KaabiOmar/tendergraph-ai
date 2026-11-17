"use client";

import Link from "next/link";
import { useId, useMemo, useState } from "react";
import { api, settle, type Problem, type RecommendationItem } from "@/lib/api/client";
import { formatDateTime, formatEur, parisDayKey } from "@/lib/format";
import { SaveButton, BTN_SECONDARY } from "./actions";
import { ScoreInline, ScoreNotice } from "./score";
import { Badge, ExternalLink, Missing, ProblemPanel } from "./ui";

type Sort = "overall" | "deadline";
const PAGE_SIZE = 20;

const field = "rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm text-slate-900";

export function RecommendationsExplorer({ initialItems, initialCursor }: { initialItems: RecommendationItem[]; initialCursor: string | null }) {
  const [items, setItems] = useState(initialItems);
  const [cursor, setCursor] = useState(initialCursor);
  const [loading, setLoading] = useState(false);
  const [problem, setProblem] = useState<Problem | null>(null);
  const [dept, setDept] = useState("");
  const [deadlineBefore, setDeadlineBefore] = useState("");
  const [includeNoDeadline, setIncludeNoDeadline] = useState(true);
  const [text, setText] = useState("");
  const [sort, setSort] = useState<Sort>("overall");
  const ids = useId();

  async function loadMore() {
    if (!cursor) return;
    setLoading(true);
    setProblem(null);
    const res = await settle(api.GET("/api/v1/recommendations", { params: { query: { limit: PAGE_SIZE, cursor } } }));
    setLoading(false);
    if (!res.ok) {
      setProblem(res.problem);
      return;
    }
    setItems((prev) => {
      const seen = new Set(prev.map((i) => i.id));
      return [...prev, ...res.data.items.filter((i) => !seen.has(i.id))];
    });
    setCursor(res.data.next_cursor ?? null);
  }

  const departments = useMemo(
    () => [...new Set(items.flatMap((i) => i.tender.departments))].sort((a, b) => a.localeCompare(b, "fr", { numeric: true })),
    [items],
  );

  const visible = useMemo(() => {
    const q = text.trim().toLocaleLowerCase("fr");
    const filtered = items.filter((i) => {
      const t = i.tender;
      if (dept && !t.departments.includes(dept)) return false;
      if (deadlineBefore) {
        const day = parisDayKey(t.deadline_at);
        if (day === null ? !includeNoDeadline : day > deadlineBefore) return false;
      }
      if (q) {
        const hay = [t.title, t.buyer_name ?? "", ...t.descriptors, ...t.cpv_codes].join(" ").toLocaleLowerCase("fr");
        if (!hay.includes(q)) return false;
      }
      return true;
    });
    return filtered.sort((a, b) => {
      if (sort === "deadline") {
        const da = a.tender.deadline_at ?? "￿";
        const db = b.tender.deadline_at ?? "￿";
        return da === db ? a.rank - b.rank : da < db ? -1 : 1;
      }
      return b.score.overall - a.score.overall || a.rank - b.rank;
    });
  }, [items, dept, deadlineBefore, includeNoDeadline, text, sort]);

  return (
    <div className="space-y-4">
      <form className="grid gap-3 rounded-lg border border-slate-200 bg-white p-4 shadow-sm sm:grid-cols-2 lg:grid-cols-5" onSubmit={(e) => e.preventDefault()} aria-label="Filtres sur les recommandations chargées">
        <div className="flex flex-col gap-1 lg:col-span-2">
          <label htmlFor={`${ids}-q`} className="text-xs font-medium text-slate-700">Recherche (titre, acheteur, descripteur, CPV)</label>
          <input id={`${ids}-q`} type="search" value={text} onChange={(e) => setText(e.target.value)} className={field} placeholder="ex. maintenance, Drupal…" />
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor={`${ids}-dept`} className="text-xs font-medium text-slate-700">Département</label>
          <select id={`${ids}-dept`} value={dept} onChange={(e) => setDept(e.target.value)} className={field}>
            <option value="">Tous</option>
            {departments.map((d) => (
              <option key={d} value={d}>{d}</option>
            ))}
          </select>
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor={`${ids}-dl`} className="text-xs font-medium text-slate-700">Date limite au plus tard le</label>
          <input id={`${ids}-dl`} type="date" value={deadlineBefore} onChange={(e) => setDeadlineBefore(e.target.value)} className={field} />
          <label className="flex items-center gap-1.5 text-xs text-slate-700">
            <input type="checkbox" checked={includeNoDeadline} onChange={(e) => setIncludeNoDeadline(e.target.checked)} />
            Inclure les avis sans date limite
          </label>
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor={`${ids}-sort`} className="text-xs font-medium text-slate-700">Trier par</label>
          <select id={`${ids}-sort`} value={sort} onChange={(e) => setSort(e.target.value as Sort)} className={field}>
            <option value="overall">Score de pertinence global</option>
            <option value="deadline">Date limite (la plus proche)</option>
          </select>
        </div>
      </form>

      <div className="flex flex-wrap items-baseline justify-between gap-2 text-sm text-slate-600">
        <p role="status" aria-live="polite">
          {visible.length} affichée{visible.length > 1 ? "s" : ""} sur {items.length} chargée{items.length > 1 ? "s" : ""}
          {cursor ? " (d'autres recommandations restent à charger)" : ""}. Les filtres portent sur les recommandations déjà chargées.
        </p>
        <ScoreNotice />
      </div>

      {visible.length === 0 ? (
        <p className="rounded-lg border border-dashed border-slate-300 bg-white p-6 text-center text-sm text-slate-600">Aucune recommandation ne correspond à ces filtres.</p>
      ) : (
        <ol className="space-y-3">
          {visible.map((item) => (
            <RecommendationRow key={item.id} item={item} />
          ))}
        </ol>
      )}

      {problem ? <ProblemPanel problem={problem} context="Chargement des recommandations" /> : null}
      {cursor ? (
        <div className="flex justify-center">
          <button type="button" onClick={loadMore} disabled={loading} className={BTN_SECONDARY}>
            {loading ? "Chargement…" : "Charger plus"}
          </button>
        </div>
      ) : items.length > 0 ? (
        <p className="text-center text-xs text-slate-500">Toutes les recommandations du dernier matching sont chargées.</p>
      ) : null}
    </div>
  );
}

function RecommendationRow({ item }: { item: RecommendationItem }) {
  const t = item.tender;
  return (
    <li className="grid gap-4 rounded-lg border border-slate-200 bg-white p-4 shadow-sm md:grid-cols-[3rem_1fr_15rem]">
      <div className="text-lg font-semibold tabular-nums text-slate-500" aria-label={`Rang ${item.rank}`}>
        #{item.rank}
      </div>
      <div className="min-w-0 space-y-1.5">
        <h3 className="font-semibold leading-snug text-slate-900">
          <Link href={`/opportunites/${item.id}`} className="hover:text-indigo-800 hover:underline">
            {t.title}
          </Link>
        </h3>
        <p className="text-sm text-slate-700">{t.buyer_name ?? <Missing>Acheteur non renseigné</Missing>}</p>
        <dl className="grid grid-cols-1 gap-x-4 gap-y-0.5 text-sm sm:grid-cols-3">
          <div>
            <dt className="text-xs text-slate-500">Département(s)</dt>
            <dd>{t.departments.length ? t.departments.join(", ") : <Missing />}</dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500">Date limite</dt>
            <dd>{t.deadline_at ? formatDateTime(t.deadline_at) : <Missing />}</dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500">Montant estimé</dt>
            <dd>{t.estimated_amount_eur != null ? formatEur(t.estimated_amount_eur) : <Missing />}</dd>
          </div>
        </dl>
        <div className="flex flex-wrap items-center gap-2 pt-1 text-sm">
          <Badge tone={item.passage_count > 0 ? "info" : "neutral"}>
            {item.passage_count} passage{item.passage_count > 1 ? "s" : ""} cité{item.passage_count > 1 ? "s" : ""}
          </Badge>
          {item.saved ? <Badge tone="success">Dans le pipeline</Badge> : null}
          {t.official_url ? <ExternalLink href={t.official_url}>Avis officiel BOAMP</ExternalLink> : <Missing>Lien officiel non renseigné</Missing>}
          <Link href={`/opportunites/${item.id}`} className="font-medium text-slate-700 underline underline-offset-2 hover:text-slate-900">
            Analyser
          </Link>
        </div>
      </div>
      <div className="flex flex-col gap-3">
        <ScoreInline score={item.score} />
        {item.saved ? null : <SaveButton tenderId={t.id} initiallySaved={false} compact />}
      </div>
    </li>
  );
}
