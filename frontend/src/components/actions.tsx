"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { api, settle, type FeedbackValue, type Problem } from "@/lib/api/client";
import { ProblemPanel } from "./ui";

const btn =
  "inline-flex items-center justify-center gap-1 rounded-md px-3 py-1.5 text-sm font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-60";
export const BTN_PRIMARY = `${btn} bg-indigo-700 text-white hover:bg-indigo-800`;
export const BTN_SECONDARY = `${btn} border border-slate-300 bg-white text-slate-800 hover:bg-slate-50`;

/** POST /opportunities/{tender_id}/save — 201 créé, 200 déjà présent. */
export function SaveButton({ tenderId, initiallySaved, compact = false }: { tenderId: string; initiallySaved: boolean; compact?: boolean }) {
  const [saved, setSaved] = useState(initiallySaved);
  const [pending, setPending] = useState(false);
  const [problem, setProblem] = useState<Problem | null>(null);

  async function save() {
    setPending(true);
    setProblem(null);
    const res = await settle(api.POST("/api/v1/opportunities/{tender_id}/save", { params: { path: { tender_id: tenderId } }, body: { status: "new" } }));
    setPending(false);
    if (res.ok) setSaved(true);
    else setProblem(res.problem);
  }

  if (saved) {
    return (
      <span className="inline-flex items-center gap-1 rounded-md bg-emerald-50 px-2 py-1 text-sm font-medium text-emerald-800 ring-1 ring-emerald-200" role="status">
        ✓ Dans le pipeline
      </span>
    );
  }
  return (
    <div className="flex flex-col gap-2">
      <button type="button" onClick={save} disabled={pending} className={compact ? BTN_SECONDARY : BTN_PRIMARY}>
        {pending ? "Ajout…" : "Ajouter au pipeline"}
      </button>
      {problem ? <ProblemPanel problem={problem} context="Ajout au pipeline impossible" /> : null}
    </div>
  );
}

/** POST /feedback — retour « Pertinent / Pas pertinent » sur une recommandation. */
export function FeedbackButtons({ recommendationId, initial }: { recommendationId: string; initial: FeedbackValue | null }) {
  const [value, setValue] = useState<FeedbackValue | null>(initial);
  const [pending, setPending] = useState<FeedbackValue | null>(null);
  const [problem, setProblem] = useState<Problem | null>(null);

  async function send(v: FeedbackValue) {
    setPending(v);
    setProblem(null);
    const res = await settle(api.POST("/api/v1/feedback", { body: { recommendation_id: recommendationId, value: v } }));
    setPending(null);
    if (res.ok) setValue(res.data.value);
    else setProblem(res.problem);
  }

  const choice = (v: FeedbackValue, label: string) => (
    <button
      type="button"
      onClick={() => send(v)}
      disabled={pending !== null}
      aria-pressed={value === v}
      className={`${value === v ? BTN_PRIMARY : BTN_SECONDARY}`}
    >
      {pending === v ? "Envoi…" : label}
    </button>
  );

  return (
    <div className="flex flex-col gap-2">
      <div role="group" aria-label="Votre avis sur cette recommandation" className="flex flex-wrap gap-2">
        {choice("relevant", "Pertinent")}
        {choice("not_relevant", "Pas pertinent")}
      </div>
      {value ? (
        <p className="text-xs text-slate-600" role="status">
          Avis enregistré : {value === "relevant" ? "pertinent" : "pas pertinent"}.
        </p>
      ) : null}
      {problem ? <ProblemPanel problem={problem} context="Avis non enregistré" /> : null}
    </div>
  );
}

const POLL_MS = 1500;
const MAX_POLLS = 400; // ~10 min

/** POST /matches/run puis interrogation de GET /matches/{job_id} jusqu'à succès ou échec. */
export function RunMatchingButton() {
  const router = useRouter();
  const [state, setState] = useState<"idle" | "queued" | "running" | "succeeded" | "failed">("idle");
  const [problem, setProblem] = useState<Problem | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => () => {
    if (timer.current) clearTimeout(timer.current);
  }, []);

  async function poll(jobId: string, attempt: number) {
    const res = await settle(api.GET("/api/v1/matches/{job_id}", { params: { path: { job_id: jobId } } }));
    if (!res.ok) {
      setState("failed");
      setProblem(res.problem);
      return;
    }
    const status = res.data.status;
    setState(status);
    if (status === "succeeded") {
      router.refresh();
      return;
    }
    if (status === "failed") return;
    if (attempt >= MAX_POLLS) {
      setState("failed");
      setProblem({ title: "Délai dépassé", status: 0, detail: `Le calcul (job ${jobId}) n'est pas terminé après ${Math.round((MAX_POLLS * POLL_MS) / 60000)} min.` });
      return;
    }
    timer.current = setTimeout(() => void poll(jobId, attempt + 1), POLL_MS);
  }

  async function run() {
    setProblem(null);
    setState("queued");
    const res = await settle(api.POST("/api/v1/matches/run"));
    if (!res.ok) {
      setState("failed");
      setProblem(res.problem);
      return;
    }
    setState(res.data.status);
    if (res.data.status === "succeeded") router.refresh();
    else if (res.data.status !== "failed") timer.current = setTimeout(() => void poll(res.data.job_id, 1), POLL_MS);
  }

  const busy = state === "queued" || state === "running";
  const message: Record<typeof state, string> = {
    idle: "",
    queued: "Calcul en file d'attente…",
    running: "Calcul des recommandations en cours…",
    succeeded: "Matching terminé, données actualisées.",
    failed: "Le matching a échoué.",
  };

  return (
    <div className="flex flex-col gap-2">
      <button type="button" onClick={run} disabled={busy} className={BTN_PRIMARY}>
        {busy ? "Matching en cours…" : "Relancer le matching"}
      </button>
      <p className="text-xs text-slate-600" role="status" aria-live="polite">
        {message[state]}
      </p>
      {problem ? <ProblemPanel problem={problem} context="Matching" /> : null}
    </div>
  );
}
