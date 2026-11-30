"use client";

import { useCallback, useEffect, useState } from "react";
import { api, settle, type Problem, type Schemas } from "@/lib/api/client";
import { BTN_SECONDARY } from "../actions";
import { INPUT } from "../forms";
import { Badge, Card, CardTitle, ProblemPanel } from "../ui";

type Task = Schemas["TaskOut"];

const GRADES = [
  {
    value: 0,
    label: "Hors sujet",
    help: "Rien à voir avec ce que fait l'entreprise.",
  },
  {
    value: 1,
    label: "Adjacent",
    help: "Domaine voisin ; elle pourrait y répondre avec un partenaire.",
  },
  {
    value: 2,
    label: "Pertinent",
    help: "Dans ses compétences ; elle pourrait candidater.",
  },
  {
    value: 3,
    label: "Cœur de métier",
    help: "Exactement le type de marché qu'elle remporte.",
  },
];

/** Écran d'annotation : profil anonymisé à gauche, avis à droite, note de 0 à 3. */
export function Annotator({ initial }: { initial: Task }) {
  const [task, setTask] = useState(initial);
  const [comment, setComment] = useState(initial.my_comment ?? "");
  const [problem, setProblem] = useState<Problem | null>(null);
  const [busy, setBusy] = useState(false);
  const item = task.item;

  const judge = useCallback(
    async (grade: number) => {
      if (!item || busy) return;
      setBusy(true);
      setProblem(null);
      const res = await settle(
        api.PUT("/api/v1/annotation/items/{item_id}/judgment", {
          params: { path: { item_id: item.id } },
          body: { grade, comment: comment.trim() || null },
        }),
      );
      setBusy(false);
      if (!res.ok) return setProblem(res.problem);
      setTask(res.data);
      setComment(res.data.my_comment ?? "");
      window.scrollTo({ top: 0 });
    },
    [busy, comment, item],
  );

  useEffect(() => {
    // Touches 0 à 3 (hors saisie du commentaire)
    function onKey(e: KeyboardEvent) {
      // Ni pendant une saisie, ni avec un modificateur (Ctrl/Cmd+0 = zoom), ni en répétition
      if (e.repeat || e.ctrlKey || e.metaKey || e.altKey) return;
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.isContentEditable ||
          ["TEXTAREA", "INPUT", "SELECT"].includes(target.tagName))
      )
        return;
      if (["0", "1", "2", "3"].includes(e.key)) void judge(Number(e.key));
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [judge]);

  const done = task.campaign.my_judgments;
  const total = task.campaign.items;
  if (!item) {
    return (
      <Card>
        <CardTitle>
          Merci : tous les avis de cette campagne sont jugés
        </CardTitle>
        <p className="text-sm text-slate-700">
          {done} note(s). Une seconde personne peut juger les mêmes avis pour
          mesurer l&apos;accord entre annotateurs.
        </p>
      </Card>
    );
  }
  const n = item.notice as Record<string, unknown>;
  const profile = item.profile as Record<string, unknown>[];

  return (
    <div className="space-y-4">
      {problem ? <ProblemPanel problem={problem} /> : null}
      <div className="flex flex-wrap items-center gap-3 text-sm text-slate-600">
        <span>
          {done} / {total} jugés
        </span>
        <div
          className="h-2 w-48 overflow-hidden rounded bg-slate-200"
          role="progressbar"
          aria-valuenow={done}
          aria-valuemin={0}
          aria-valuemax={total}
        >
          <div
            className="h-full bg-sky-600"
            style={{ width: `${(100 * done) / Math.max(total, 1)}%` }}
          />
        </div>
        <span>Avis n° {item.position}</span>
      </div>
      <div className="grid gap-4 lg:grid-cols-[20rem_1fr]">
        <Card>
          <CardTitle>{item.company_label}</CardTitle>
          <p className="mb-2 text-xs text-slate-500">
            Marchés publics remportés auparavant (anonymisée)
          </p>
          <ul className="space-y-2 text-sm">
            {profile.map((p, i) => (
              <li key={i}>
                <p className="text-slate-900">{String(p.title)}</p>
                <p className="text-xs text-slate-500">
                  {p.buyer_name
                    ? String(p.buyer_name)
                    : "Acheteur non renseigné"}{" "}
                  · {String(p.published_on)}
                </p>
              </li>
            ))}
          </ul>
        </Card>
        <Card>
          <CardTitle>{String(n.title)}</CardTitle>
          <p className="mb-2 text-xs text-slate-500">
            {n.buyer_name ? String(n.buyer_name) : "Acheteur non renseigné"} ·{" "}
            {String(n.published_on)}
            {Array.isArray(n.departments) && n.departments.length
              ? ` · ${n.departments.join(", ")}`
              : ""}
            {Array.isArray(n.cpv_codes) && n.cpv_codes.length
              ? ` · CPV ${n.cpv_codes.slice(0, 3).join(", ")}`
              : ""}
          </p>
          {n.description ? (
            <p className="whitespace-pre-line text-sm text-slate-700">
              {String(n.description)}
            </p>
          ) : null}

          <div className="mt-4 border-t border-slate-200 pt-4">
            <p className="mb-2 text-sm font-medium text-slate-900">
              Cet avis est-il pertinent pour {item.company_label} ?
            </p>
            <div className="grid gap-2 sm:grid-cols-4">
              {GRADES.map((g) => (
                <button
                  key={g.value}
                  type="button"
                  disabled={busy}
                  onClick={() => void judge(g.value)}
                  className={`${BTN_SECONDARY} flex flex-col items-start text-left ${task.my_grade === g.value ? "ring-2 ring-sky-600" : ""}`}
                  title={g.help}
                >
                  <span className="font-medium">
                    {g.value} · {g.label}
                  </span>
                  <span className="text-xs font-normal text-slate-500">
                    {g.help}
                  </span>
                </button>
              ))}
            </div>
            <label className="mt-3 block text-sm">
              <span className="text-slate-600">Commentaire (facultatif)</span>
              <textarea
                className={`${INPUT} mt-1 w-full`}
                rows={2}
                value={comment}
                onChange={(e) => setComment(e.target.value)}
              />
            </label>
            <p className="mt-2 text-xs text-slate-500">
              Raccourcis : touches 0 à 3. La méthode qui a proposé l&apos;avis
              et l&apos;issue réelle ne sont pas affichées.
              {task.my_grade != null ? (
                <Badge tone="info">Votre note actuelle : {task.my_grade}</Badge>
              ) : null}
            </p>
          </div>
        </Card>
      </div>
    </div>
  );
}
