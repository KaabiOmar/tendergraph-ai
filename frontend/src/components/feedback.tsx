"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, settle, type Problem, type Schemas } from "@/lib/api/client";
import { formatDateTime } from "@/lib/format";
import { BTN_PRIMARY, BTN_SECONDARY } from "./actions";
import { Badge, ProblemPanel } from "./ui";

export type Feedback = Schemas["FeedbackOut"];
type Reason = Schemas["FeedbackRequest"]["reason_codes"] extends (infer R)[] | undefined ? R : never;
type Label = "relevant" | "not_relevant";

const REASONS: { id: Reason; label: string; step: string }[] = [
  { id: "services", label: "Prestations", step: "services" },
  { id: "skills", label: "Compétences", step: "skills" },
  { id: "sector", label: "Secteur", step: "domains" },
  { id: "location", label: "Localisation", step: "locations" },
  { id: "budget", label: "Budget", step: "preferences" },
  { id: "availability", label: "Disponibilité", step: "capacity" },
  { id: "other", label: "Autre", step: "review" },
];
const STATUS: Record<Feedback["status"], { label: string; tone: "neutral" | "info" | "success" | "warning" | "danger" }> = {
  received: { label: "Enregistré — recalcul en cours", tone: "info" },
  applied: { label: "Classement recalculé", tone: "success" },
  ignored: { label: "Enregistré, sans apprentissage", tone: "warning" },
  failed: { label: "Échec du recalcul", tone: "danger" },
  undone: { label: "Annulé", tone: "neutral" },
};
const FINAL = new Set(["applied", "ignored", "failed", "undone"]);
const pct = (v: number) => `${Math.round(v * 100)} %`;

/**
 * Flux SSE des retours traités de l'organisation (`/api/v1/recommendations/events`).
 * Les abonnés reçoivent `{feedback_id, status, ...}` ; reconnexion automatique.
 */
const listeners = new Set<(e: { feedback_id: string; status: string }) => void>();
let source: EventSource | null = null;

let reconnect: ReturnType<typeof setTimeout> | null = null;

function open() {
  if (source || typeof window === "undefined" || listeners.size === 0) return;
  const es = new EventSource("/api/v1/recommendations/events");
  source = es;
  es.addEventListener("feedback", (msg) => {
    try {
      const data = JSON.parse((msg as MessageEvent<string>).data);
      listeners.forEach((l) => l(data));
    } catch {
      /* message mal formé : ignoré */
    }
  });
  // Le navigateur abandonne après une réponse en erreur (API redémarrée, session
  // expirée) : on recrée le flux après une pause, tant que des pages l'écoutent
  es.onerror = () => {
    if (es.readyState === EventSource.CLOSED && source === es) {
      source = null;
      if (!reconnect) {
        reconnect = setTimeout(() => {
          reconnect = null;
          open();
        }, 3000);
      }
    }
  };
}

function subscribe(fn: (e: { feedback_id: string; status: string }) => void) {
  listeners.add(fn);
  open();
  return () => {
    listeners.delete(fn);
    if (listeners.size === 0 && source) {
      source.close();
      source = null;
    }
  };
}

/** Appelle `onEvent` à chaque retour traité (toute page de l'organisation). */
export function useFeedbackEvents(onEvent: (e: { feedback_id: string; status: string }) => void) {
  const latest = useRef(onEvent);
  useEffect(() => {
    latest.current = onEvent;
  });
  useEffect(() => subscribe((e) => latest.current(e)), []);
}

/** Attend l'état final d'un retour : événement SSE, ou interrogation si le flux est muet. */
async function waitFinal(id: string, timeoutMs = 15000): Promise<Feedback | Problem> {
  const started = Date.now();
  let resolveEvent: (() => void) | null = null;
  const unsubscribe = subscribe((e) => {
    if (e.feedback_id === id && FINAL.has(e.status)) resolveEvent?.();
  });
  try {
    while (Date.now() - started < timeoutMs) {
      const res = await settle(api.GET("/api/v1/feedback/{feedback_id}", { params: { path: { feedback_id: id } } }));
      if (!res.ok) return res.problem;
      if (FINAL.has(res.data.status)) return res.data;
      await new Promise<void>((resolve) => {
        resolveEvent = resolve;
        setTimeout(resolve, 600);
      });
    }
    return { title: "Recalcul toujours en cours", status: 0, detail: "Réessayez dans un instant." };
  } finally {
    unsubscribe();
  }
}

function newKey(): string {
  return crypto.randomUUID().replaceAll("-", "");
}

/** Envoie un retour et suit son traitement jusqu'à l'état final (jamais simulé). */
export function useSubmitFeedback(recommendationId: string, onFinal?: (f: Feedback) => void) {
  const [current, setCurrent] = useState<Feedback | null>(null);
  const [problem, setProblem] = useState<Problem | null>(null);
  const [pending, setPending] = useState(false);

  const submit = useCallback(
    async (body: { label?: Label | null; desired_score?: number | null; reason_codes?: Reason[]; comment?: string | null }) => {
      setPending(true);
      setProblem(null);
      const res = await settle(
        api.POST("/api/v1/feedback", {
          body: { recommendation_id: recommendationId, idempotency_key: newKey(), reason_codes: [], ...body },
        }),
      );
      if (!res.ok) {
        setPending(false);
        return setProblem(res.problem);
      }
      setCurrent(res.data); // accusé de réception immédiat
      const final = await waitFinal(res.data.id);
      setPending(false);
      if ("id" in final) {
        setCurrent(final);
        onFinal?.(final);
      } else setProblem(final);
    },
    [recommendationId, onFinal],
  );
  return { current, setCurrent, problem, pending, submit };
}

export function FeedbackStatus({ feedback, onRetry }: { feedback: Feedback; onRetry?: () => void }) {
  const s = STATUS[feedback.status];
  const target = feedback.changes.find((c) => c.recommendation_id === feedback.recommendation_id);
  return (
    <div role="status" aria-live="polite" className="space-y-1.5 rounded-md bg-slate-50 p-3 text-sm">
      <p className="flex flex-wrap items-center gap-2">
        <Badge tone={s.tone}>{s.label}</Badge>
        {feedback.latency_ms != null && feedback.status !== "received" ? (
          <span className="text-xs text-slate-600">en {Math.round(feedback.latency_ms)} ms</span>
        ) : null}
        {feedback.personalized_version_after != null ? (
          <span className="text-xs text-slate-600">modèle personnalisé v{feedback.personalized_version_after}</span>
        ) : null}
      </p>
      {feedback.detail ? <p className="text-xs text-slate-700">{feedback.detail}</p> : null}
      {target ? (
        <p>
          Cet avis : <strong>{pct(target.old_overall)}</strong> → <strong>{pct(target.new_overall)}</strong> (rang {target.old_rank} →{" "}
          {target.new_rank})
        </p>
      ) : null}
      {feedback.changes.length > 1 ? (
        <details>
          <summary className="cursor-pointer text-xs text-slate-700">
            {feedback.changes.length - (target ? 1 : 0)} autre(s) avis recalculé(s)
          </summary>
          <ul className="mt-1 space-y-0.5 text-xs text-slate-700">
            {feedback.changes
              .filter((c) => c.recommendation_id !== feedback.recommendation_id)
              .map((c) => (
                <li key={c.recommendation_id}>
                  <Link href={`/opportunites/${c.recommendation_id}`} className="underline">
                    {c.tender_title.slice(0, 70)}
                  </Link>{" "}
                  : {pct(c.old_overall)} → {pct(c.new_overall)} (rang {c.old_rank} → {c.new_rank})
                </li>
              ))}
          </ul>
        </details>
      ) : null}
      {feedback.status === "failed" && onRetry ? (
        <button type="button" className={BTN_SECONDARY} onClick={onRetry}>
          Réessayer
        </button>
      ) : null}
    </div>
  );
}

/** Retour complet sur une recommandation (page d'analyse). */
export function FeedbackPanel({ recommendationId, currentScore }: { recommendationId: string; currentScore: number }) {
  const router = useRouter();
  const [history, setHistory] = useState<Feedback[]>([]);
  const [open, setOpen] = useState(false);
  const [desired, setDesired] = useState<number>(Math.round(currentScore * 100));
  const [reasons, setReasons] = useState<Reason[]>([]);
  const [comment, setComment] = useState("");
  const [problem, setProblem] = useState<Problem | null>(null);

  const reloadHistory = useCallback(async () => {
    const res = await settle(api.GET("/api/v1/feedback", { params: { query: { recommendation_id: recommendationId, limit: 20 } } }));
    if (res.ok) setHistory(res.data.items);
  }, [recommendationId]);

  const onFinal = useCallback(() => {
    void reloadHistory();
    router.refresh(); // scores et rangs affichés côté serveur
  }, [reloadHistory, router]);
  const { current, setCurrent, problem: sendProblem, pending, submit } = useSubmitFeedback(recommendationId, onFinal);

  useEffect(() => {
    // Chargement initial de l'historique (réponse asynchrone)
    let alive = true;
    void settle(api.GET("/api/v1/feedback", { params: { query: { recommendation_id: recommendationId, limit: 20 } } })).then((res) => {
      if (alive && res.ok) setHistory(res.data.items);
    });
    return () => {
      alive = false;
    };
  }, [recommendationId]);

  async function undo(id: string) {
    setProblem(null);
    const res = await settle(api.POST("/api/v1/feedback/{feedback_id}/undo", { params: { path: { feedback_id: id } } }));
    if (!res.ok) return setProblem(res.problem);
    setCurrent(res.data);
    await reloadHistory();
    router.refresh();
  }

  async function retry(id: string) {
    const res = await settle(api.POST("/api/v1/feedback/{feedback_id}/retry", { params: { path: { feedback_id: id } } }));
    if (!res.ok) return setProblem(res.problem);
    const final = await waitFinal(id);
    if ("id" in final) setCurrent(final);
    await reloadHistory();
    router.refresh();
  }

  const label = desired <= 40 ? "non pertinent" : desired >= 60 ? "pertinent" : "incertain (aucun apprentissage)";
  const profileSteps = [...new Set(reasons.map((r) => REASONS.find((x) => x.id === r)?.step).filter(Boolean))] as string[];

  return (
    <div className="space-y-3">
      <div role="group" aria-label="Votre avis sur cette recommandation" className="flex flex-wrap gap-2">
        <button type="button" className={BTN_SECONDARY} disabled={pending} onClick={() => void submit({ label: "relevant" })}>
          👍 Pertinent
        </button>
        <button type="button" className={BTN_SECONDARY} disabled={pending} onClick={() => void submit({ label: "not_relevant" })}>
          👎 Pas pertinent
        </button>
        <button type="button" className={BTN_SECONDARY} aria-expanded={open} onClick={() => setOpen((o) => !o)}>
          Contester le score
        </button>
      </div>

      {open ? (
        <form
          className="space-y-3 rounded-md border border-slate-200 p-3 text-sm"
          onSubmit={(e) => {
            e.preventDefault();
            void submit({ desired_score: desired, reason_codes: reasons, comment: comment.trim() || null });
          }}
        >
          <label className="block">
            <span className="font-medium">Score que vous jugez juste : {desired} / 100</span>
            <input type="range" min={0} max={100} value={desired} onChange={(e) => setDesired(Number(e.target.value))} className="mt-1 w-full" />
            <span className="text-xs text-slate-600">
              Score actuel {Math.round(currentScore * 100)}. Interprété comme : <strong>{label}</strong> (≤ 40 non pertinent, ≥ 60 pertinent).
              Votre note est conservée ; le modèle n&apos;est pas réglé pour l&apos;atteindre exactement.
            </span>
          </label>
          <fieldset>
            <legend className="font-medium">Motifs</legend>
            <div className="mt-1 flex flex-wrap gap-3">
              {REASONS.map((r) => (
                <label key={r.id} className="inline-flex items-center gap-1">
                  <input
                    type="checkbox"
                    checked={reasons.includes(r.id)}
                    onChange={(e) => setReasons((xs) => (e.target.checked ? [...xs, r.id] : xs.filter((x) => x !== r.id)))}
                  />
                  {r.label}
                </label>
              ))}
            </div>
            <p className="mt-1 text-xs text-slate-600">Un motif limite ce que le modèle apprend (« Localisation » n&apos;agit que sur la géographie).</p>
          </fieldset>
          <label className="block">
            <span className="font-medium">Commentaire (facultatif)</span>
            <textarea rows={2} maxLength={2000} value={comment} onChange={(e) => setComment(e.target.value)} className="mt-1 block w-full rounded-md border border-slate-300 px-2 py-1" />
          </label>
          <button type="submit" className={BTN_PRIMARY} disabled={pending}>
            {pending ? "Recalcul…" : "Envoyer et recalculer"}
          </button>
          {profileSteps.length ? (
            <p className="text-xs text-slate-700">
              Une information du profil est fausse ? Le retour ne la modifie pas : corrigez-la vous-même dans{" "}
              <Link href="/onboarding" className="font-medium text-indigo-700 underline">
                votre profil
              </Link>
              .
            </p>
          ) : null}
        </form>
      ) : null}

      {current ? <FeedbackStatus feedback={current} onRetry={() => void retry(current.id)} /> : null}
      {sendProblem ? <ProblemPanel problem={sendProblem} context="Retour non enregistré" /> : null}
      {problem ? <ProblemPanel problem={problem} context="Action impossible" /> : null}

      {history.length ? (
        <div>
          <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Historique de vos retours sur cet avis</p>
          <ul className="mt-1 divide-y divide-slate-100 text-sm">
            {history.map((h) => (
              <li key={h.id} className="flex flex-wrap items-center justify-between gap-2 py-1.5">
                <span>
                  {formatDateTime(h.created_at)} ·{" "}
                  {h.label ? (h.label === "relevant" ? "pertinent" : "non pertinent") : `note ${h.desired_score}/100`}
                  {h.reason_codes.length ? ` · ${h.reason_codes.map((r) => REASONS.find((x) => x.id === r)?.label ?? r).join(", ")}` : ""} ·{" "}
                  <Badge tone={STATUS[h.status].tone}>{STATUS[h.status].label}</Badge>
                </span>
                {h.status === "applied" || h.status === "ignored" ? (
                  <button type="button" className="text-xs text-rose-700 underline" onClick={() => void undo(h.id)}>
                    Annuler
                  </button>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}

/** Boutons rapides dans la liste des opportunités. */
export function QuickFeedback({ recommendationId, onFinal }: { recommendationId: string; onFinal: (f: Feedback) => void }) {
  const { current, problem, pending, submit } = useSubmitFeedback(recommendationId, onFinal);
  return (
    <div className="space-y-1">
      <div className="flex gap-1">
        <button type="button" disabled={pending} className={BTN_SECONDARY} onClick={() => void submit({ label: "relevant" })} aria-label="Pertinent">
          👍
        </button>
        <button type="button" disabled={pending} className={BTN_SECONDARY} onClick={() => void submit({ label: "not_relevant" })} aria-label="Pas pertinent">
          👎
        </button>
      </div>
      {pending ? <p className="text-xs text-slate-600">Recalcul…</p> : null}
      {current && !pending ? <Badge tone={STATUS[current.status].tone}>{STATUS[current.status].label}</Badge> : null}
      {problem ? <p className="text-xs text-rose-700">{problem.title}</p> : null}
    </div>
  );
}
