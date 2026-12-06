"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { api, settle, type Descriptor, type OnboardingState, type Problem, type Schemas } from "@/lib/api/client";
import { BTN_PRIMARY, BTN_SECONDARY } from "../actions";
import { ProblemPanel } from "../ui";
import {
  CapacityStep,
  DocumentsStep,
  PreferencesStep,
  ReferencesStep,
  ReviewStep,
} from "./steps-b";
import { DomainsStep, IdentityStep, LocationsStep, ServicesStep, SkillsStep } from "./steps-a";

export type Step = OnboardingState["current_step"];
export type PatchBody = Schemas["OnboardingPatchBody"];
export type Patch = NonNullable<PatchBody["patch"]>;
type SaveStatus = "idle" | "pending" | "saved" | "error";

export const STEPS: { id: Step; label: string; help: string }[] = [
  { id: "identity", label: "Identité", help: "Qui êtes-vous ? Le SIREN permet de préremplir les informations publiques." },
  { id: "domains", label: "Domaines", help: "Vos domaines d'activité, avec le vocabulaire des avis BOAMP." },
  { id: "services", label: "Prestations", help: "Ce que vous vendez : chaque prestation sert de requête au moteur." },
  { id: "skills", label: "Compétences", help: "Compétences et niveaux ; confirmez celles déduites de vos marchés." },
  { id: "locations", label: "Localisation", help: "Siège, agences et zones où vous intervenez réellement." },
  { id: "capacity", label: "Capacité", help: "Effectif et disponibilité pour répondre." },
  { id: "preferences", label: "Préférences", help: "Budgets, exclusions, et ce qui est strict ou seulement souhaité." },
  { id: "references", label: "Références", help: "Marchés remportés : importés du BOAMP ou déclarés." },
  { id: "documents", label: "Documents", help: "Facultatif : attestations, certifications, CV." },
  { id: "review", label: "Récapitulatif", help: "Vérifiez puis validez votre profil." },
];

type Ctx = {
  state: OnboardingState;
  descriptors: Descriptor[];
  /** Enregistre une étape (sauvegarde automatique) ; `navigate` change aussi l'étape courante. */
  save: (body: Patch | null, navigate?: Step) => Promise<boolean>;
  /** Recharge l'état depuis l'API (après un import ou un téléversement) et réinitialise les brouillons. */
  reload: (next?: OnboardingState) => Promise<void>;
  registerFlush: (fn: (() => Promise<boolean>) | null) => void;
  /** Enregistre tout de suite le brouillon de l'étape affichée. */
  flush: () => Promise<boolean>;
  goTo: (step: Step) => void;
};

const WizardContext = createContext<Ctx | null>(null);

export function useWizard(): Ctx {
  const ctx = useContext(WizardContext);
  if (!ctx) throw new Error("useWizard hors du wizard");
  return ctx;
}

/**
 * Sauvegarde automatique d'un brouillon d'étape : 800 ms après la dernière
 * modification, et immédiatement avant de changer d'étape.
 */
export function useAutosave<T>(draft: T, toPatch: (d: T) => Patch, valid = true) {
  const { save, registerFlush } = useWizard();
  // Dernier contenu enregistré : on ne sauvegarde que ce qui a réellement changé
  const savedJson = useRef(JSON.stringify(draft));
  const latest = useRef({ draft, toPatch, valid });
  // Une seule sauvegarde à la fois : la suivante attend la précédente, puis repart
  // du brouillon le plus récent (jamais d'ancienne version qui écrase la nouvelle)
  const inFlight = useRef<Promise<boolean> | null>(null);
  useLayoutEffect(() => {
    latest.current = { draft, toPatch, valid };
  });

  const flush = useCallback(async (): Promise<boolean> => {
    while (inFlight.current) await inFlight.current;
    const { draft: d, toPatch: tp, valid: ok } = latest.current;
    const json = JSON.stringify(d);
    if (json === savedJson.current) return true;
    if (!ok) return false;
    const run = save(tp(d)).then((done) => {
      if (done) savedJson.current = json;
      return done;
    });
    inFlight.current = run;
    try {
      return await run;
    } finally {
      inFlight.current = null;
    }
  }, [save]);

  useEffect(() => {
    registerFlush(flush);
    // Fermeture de l'onglet ou changement d'application : on enregistre
    const onHide = () => {
      if (document.visibilityState === "hidden") void flush();
    };
    document.addEventListener("visibilitychange", onHide);
    window.addEventListener("pagehide", onHide);
    return () => {
      document.removeEventListener("visibilitychange", onHide);
      window.removeEventListener("pagehide", onHide);
      registerFlush(null);
    };
  }, [flush, registerFlush]);

  useEffect(() => {
    if (JSON.stringify(draft) === savedJson.current) return;
    const t = setTimeout(() => void flush(), 800);
    return () => clearTimeout(t);
  }, [draft, flush]);
}

export function Wizard({
  initial,
  descriptors,
  startStep,
}: {
  initial: OnboardingState;
  descriptors: Descriptor[];
  /** Étape ouverte d'emblée (lien « Ajouter dans mes documents » de la matrice). */
  startStep?: string;
}) {
  const [state, setState] = useState(initial);
  const [step, setStep] = useState<Step>(
    STEPS.find((s) => s.id === startStep)?.id ?? initial.current_step,
  );
  const [status, setStatus] = useState<SaveStatus>("idle");
  const [problem, setProblem] = useState<Problem | null>(null);
  const [resetKey, setResetKey] = useState(0);
  const flushRef = useRef<(() => Promise<boolean>) | null>(null);
  const companyId = state.company_id;

  const save = useCallback(
    async (patch: Patch | null, navigate?: Step) => {
      setStatus("pending");
      const res = await settle(
        api.PATCH("/api/v1/companies/{company_id}/onboarding", {
          params: { path: { company_id: companyId } },
          body: { patch, current_step: navigate ?? null },
        }),
      );
      if (!res.ok) {
        setStatus("error");
        setProblem(res.problem);
        return false;
      }
      setProblem(null);
      setStatus("saved");
      setState(res.data);
      return true;
    },
    [companyId],
  );

  const reload = useCallback(
    async (next?: OnboardingState) => {
      // Le brouillon en cours est enregistré avant d'être remplacé par l'état serveur
      if (flushRef.current) await flushRef.current();
      if (next) setState(next);
      else {
        const res = await settle(api.GET("/api/v1/companies/{company_id}/onboarding", { params: { path: { company_id: companyId } } }));
        if (!res.ok) return setProblem(res.problem);
        setState(res.data);
      }
      setResetKey((k) => k + 1);
    },
    [companyId],
  );

  const registerFlush = useCallback((fn: (() => Promise<boolean>) | null) => {
    flushRef.current = fn;
  }, []);

  const goTo = useCallback(
    async (target: Step) => {
      const ok = flushRef.current ? await flushRef.current() : true;
      if (!ok) {
        setStatus("error");
        setProblem((p) => p ?? { title: "Étape incomplète ou invalide", status: 0, detail: "Corrigez les champs signalés avant de continuer." });
        return;
      }
      // Mémorise l'étape pour reprendre plus tard (navigation seule, aucune donnée)
      if (await save(null, target)) {
        setStep(target);
        window.scrollTo({ top: 0, behavior: "smooth" });
      }
    },
    [save],
  );

  const index = STEPS.findIndex((s) => s.id === step);
  const meta = STEPS[index];
  const flush = useCallback(async () => (flushRef.current ? flushRef.current() : true), []);
  const ctx: Ctx = { state, descriptors, save, reload, registerFlush, flush, goTo: (s) => void goTo(s) };

  return (
    <WizardContext.Provider value={ctx}>
      <div className="grid gap-6 lg:grid-cols-[220px_1fr]">
        <aside aria-label="Étapes du profil">
          <ProgressBar percent={state.completeness.percent} />
          <ol className="mt-4 space-y-1 text-sm">
            {STEPS.map((s, i) => {
              const section = state.completeness.sections.find((x) => x.step === s.id);
              const done = section ? section.filled === section.total : false;
              return (
                <li key={s.id}>
                  <button
                    type="button"
                    onClick={() => void goTo(s.id)}
                    aria-current={s.id === step ? "step" : undefined}
                    className={`flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left ${s.id === step ? "bg-indigo-50 font-semibold text-indigo-900" : "text-slate-700 hover:bg-slate-100"}`}
                  >
                    <span className={`inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-xs ${done ? "bg-emerald-600 text-white" : "bg-slate-200 text-slate-700"}`}>
                      {done ? "✓" : i + 1}
                    </span>
                    {s.label}
                  </button>
                </li>
              );
            })}
          </ol>
        </aside>
        <section className="min-w-0 space-y-4">
          <header className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <p className="text-xs font-medium uppercase tracking-wide text-slate-500">
                Étape {index + 1} sur {STEPS.length}
              </p>
              <h2 className="text-xl font-semibold text-slate-900">{meta.label}</h2>
              <p className="text-sm text-slate-600">{meta.help}</p>
            </div>
            <SaveIndicator status={status} />
          </header>
          {problem ? <ProblemPanel problem={problem} context="Enregistrement refusé" /> : null}
          <StepBody step={step} resetKey={resetKey} />
          <nav className="flex flex-wrap justify-between gap-2 border-t border-slate-200 pt-4" aria-label="Navigation du wizard">
            <button type="button" className={BTN_SECONDARY} disabled={index === 0} onClick={() => void goTo(STEPS[index - 1].id)}>
              ← Précédent
            </button>
            {index < STEPS.length - 1 ? (
              <button type="button" className={BTN_PRIMARY} onClick={() => void goTo(STEPS[index + 1].id)}>
                Enregistrer et continuer →
              </button>
            ) : null}
          </nav>
        </section>
      </div>
    </WizardContext.Provider>
  );
}

function StepBody({ step, resetKey }: { step: Step; resetKey: number }) {
  const key = `${step}-${resetKey}`;
  const bodies: Record<Step, ReactNode> = {
    identity: <IdentityStep key={key} />,
    domains: <DomainsStep key={key} />,
    services: <ServicesStep key={key} />,
    skills: <SkillsStep key={key} />,
    locations: <LocationsStep key={key} />,
    capacity: <CapacityStep key={key} />,
    preferences: <PreferencesStep key={key} />,
    references: <ReferencesStep key={key} />,
    documents: <DocumentsStep key={key} />,
    review: <ReviewStep key={key} />,
  };
  return <div className="space-y-5">{bodies[step]}</div>;
}

function ProgressBar({ percent }: { percent: number }) {
  return (
    <div>
      <div className="flex justify-between text-xs text-slate-600">
        <span>Profil complété</span>
        <span className="tabular-nums font-medium text-slate-900">{percent} %</span>
      </div>
      <div className="mt-1 h-2 rounded bg-slate-200" role="progressbar" aria-valuenow={percent} aria-valuemin={0} aria-valuemax={100}>
        <div className="h-2 rounded bg-indigo-600" style={{ width: `${percent}%` }} />
      </div>
    </div>
  );
}

function SaveIndicator({ status }: { status: SaveStatus }) {
  const text: Record<SaveStatus, string> = {
    idle: "",
    pending: "Enregistrement…",
    saved: "✓ Enregistré",
    error: "Non enregistré",
  };
  const tone = status === "error" ? "text-rose-700" : status === "saved" ? "text-emerald-700" : "text-slate-500";
  return (
    <p role="status" aria-live="polite" className={`text-sm ${tone}`}>
      {text[status]}
    </p>
  );
}

export function SectionCard({ title, children, aside }: { title: string; children: ReactNode; aside?: ReactNode }) {
  return (
    <section className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-base font-semibold text-slate-900">{title}</h3>
        {aside}
      </div>
      <div className="space-y-4">{children}</div>
    </section>
  );
}

export function ProvenanceBadge({ field }: { field: string }) {
  const { state } = useWizard();
  const p = state.provenance[field];
  if (!p) return null;
  const label = p.source === "sirene" ? "SIRENE" : p.source === "boamp_award" ? "BOAMP" : "Déclaré";
  return (
    <span
      title={`Source : ${label}, mise à jour le ${new Date(p.updated_at).toLocaleDateString("fr-FR")}`}
      className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-700 ring-1 ring-slate-200"
    >
      {label}
    </span>
  );
}
