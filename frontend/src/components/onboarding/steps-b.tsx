"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { api, settle, toProblem, type AwardCandidate, type OnboardingState, type Problem } from "@/lib/api/client";
import { formatDay } from "@/lib/format";
import { BTN_PRIMARY, BTN_SECONDARY } from "../actions";
import { Field, INPUT, TagInput, numberOrNull, textOrNull } from "../forms";
import { Badge, ExternalLink, Missing, ProblemPanel } from "../ui";
import { normalizeDepartment } from "./steps-a";
import { STEPS, SectionCard, useAutosave, useWizard } from "./wizard";

// --- 6. Capacité ------------------------------------------------------------------------

type Capacity = OnboardingState["capacity"];

export function CapacityStep() {
  const { state } = useWizard();
  const [d, setD] = useState<Capacity>(state.capacity);
  useAutosave(d, (x) => ({ step: "capacity", data: x }));
  return (
    <SectionCard title="Capacité de réponse">
      <p className="text-sm text-slate-600">Laissez vide ce que vous ne savez pas : une valeur inconnue n&apos;est jamais remplacée par 0.</p>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Effectif" htmlFor="headcount">
          <input id="headcount" type="number" min={1} className={INPUT} value={d.headcount ?? ""} onChange={(e) => setD({ ...d, headcount: numberOrNull(e.target.value) })} />
        </Field>
        <Field label="Réponses possibles par mois" htmlFor="bids" hint="Nombre de dossiers que l'équipe peut préparer.">
          <input id="bids" type="number" min={0} className={INPUT} value={d.bid_capacity_per_month ?? ""} onChange={(e) => setD({ ...d, bid_capacity_per_month: numberOrNull(e.target.value) })} />
        </Field>
        <Field label="Disponible à partir du" htmlFor="available">
          <input id="available" type="date" className={INPUT} value={d.available_from ?? ""} onChange={(e) => setD({ ...d, available_from: e.target.value || null })} />
        </Field>
      </div>
      <Field label="Moyens techniques" htmlFor="means" hint="Outils, environnements, hébergement, matériel…">
        <textarea id="means" rows={3} className={INPUT} value={d.technical_means ?? ""} onChange={(e) => setD({ ...d, technical_means: textOrNull(e.target.value) })} />
      </Field>
    </SectionCard>
  );
}

// --- 7. Préférences ---------------------------------------------------------------------

type Prefs = {
  min_amount_eur: number | null;
  max_amount_eur: number | null;
  min_days_before_deadline: number;
  excluded_sectors: string[];
  excluded_departments: string[];
  constraints: string | null;
  strict_criteria: ("intervention_zone" | "max_amount" | "min_amount" | "contract_types")[];
};

const STRICT: { id: Prefs["strict_criteria"][number]; label: string }[] = [
  { id: "intervention_zone", label: "Zone d'intervention : écarter les avis situés hors de mes zones" },
  { id: "max_amount", label: "Montant maximum : écarter les avis au montant estimé supérieur" },
  { id: "min_amount", label: "Montant minimum : écarter les avis au montant estimé inférieur" },
  { id: "contract_types", label: "Types de marchés : écarter les autres types" },
];

export function PreferencesStep() {
  const { state, descriptors } = useWizard();
  const p = state.preferences;
  const [d, setD] = useState<Prefs>({
    min_amount_eur: p.min_amount_eur ?? null,
    max_amount_eur: p.max_amount_eur ?? null,
    min_days_before_deadline: p.min_days_before_deadline ?? 7,
    excluded_sectors: p.excluded_sectors ?? [],
    excluded_departments: p.excluded_departments ?? [],
    constraints: p.constraints ?? null,
    strict_criteria: (p.strict_criteria ?? []) as Prefs["strict_criteria"],
  });
  const budgetOk = d.min_amount_eur == null || d.max_amount_eur == null || d.min_amount_eur <= d.max_amount_eur;
  const strictOk =
    (!d.strict_criteria.includes("max_amount") || d.max_amount_eur != null) &&
    (!d.strict_criteria.includes("min_amount") || d.min_amount_eur != null);
  useAutosave(d, (x) => ({ step: "preferences", data: x }), budgetOk && strictOk);

  return (
    <>
      <SectionCard title="Budget et délais">
        <div className="grid gap-4 sm:grid-cols-3">
          <Field label="Montant minimum (€ HT)" htmlFor="min">
            <input id="min" type="number" min={0} className={INPUT} value={d.min_amount_eur ?? ""} onChange={(e) => setD({ ...d, min_amount_eur: numberOrNull(e.target.value) })} />
          </Field>
          <Field label="Montant maximum (€ HT)" htmlFor="max" hint={budgetOk ? undefined : "Le minimum dépasse le maximum."}>
            <input id="max" type="number" min={1} className={INPUT} value={d.max_amount_eur ?? ""} aria-invalid={!budgetOk} onChange={(e) => setD({ ...d, max_amount_eur: numberOrNull(e.target.value) })} />
          </Field>
          <Field label="Délai minimal pour répondre (jours)" required htmlFor="days">
            <input
              id="days"
              type="number"
              min={0}
              max={180}
              className={INPUT}
              value={d.min_days_before_deadline}
              onChange={(e) => setD({ ...d, min_days_before_deadline: Math.max(0, Math.min(180, Number(e.target.value) || 0)) })}
            />
          </Field>
        </div>
      </SectionCard>
      <SectionCard title="Critères stricts ou préférences souples" aside={<Badge tone="warning">Impact direct sur les résultats</Badge>}>
        <p className="text-sm text-slate-600">
          Par défaut tout est une préférence : rien n&apos;est écarté. Cochez un critère pour le rendre strict. Un avis qui ne précise pas
          l&apos;information concernée n&apos;est jamais écarté.
        </p>
        <ul className="space-y-1 text-sm">
          {STRICT.map((c) => (
            <li key={c.id}>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={d.strict_criteria.includes(c.id)}
                  onChange={(e) =>
                    setD({ ...d, strict_criteria: e.target.checked ? [...d.strict_criteria, c.id] : d.strict_criteria.filter((x) => x !== c.id) })
                  }
                />
                {c.label}
              </label>
            </li>
          ))}
        </ul>
        {!strictOk ? <p className="text-sm text-rose-700">Indiquez le montant correspondant au critère strict choisi.</p> : null}
      </SectionCard>
      <SectionCard title="Exclusions (toujours appliquées)">
        <Field label="Domaines exclus" hint="Descripteurs BOAMP : les avis qui en portent un sont écartés.">
          <TagInput values={d.excluded_sectors} onChange={(v) => setD({ ...d, excluded_sectors: v })} suggestions={descriptors.map((x) => x.label)} />
        </Field>
        <Field label="Départements exclus" hint="Un avis n'est écarté que si tous ses départements sont exclus.">
          <TagInput values={d.excluded_departments} onChange={(v) => setD({ ...d, excluded_departments: v.map(normalizeDepartment) })} placeholder="ex. 13, 2A, 971" />
        </Field>
        <Field label="Autres contraintes" htmlFor="constraints" hint="Texte libre, conservé dans le profil (pas encore lu par le moteur).">
          <textarea id="constraints" rows={2} className={INPUT} value={d.constraints ?? ""} onChange={(e) => setD({ ...d, constraints: textOrNull(e.target.value) })} />
        </Field>
      </SectionCard>
    </>
  );
}

// --- 8. Références ----------------------------------------------------------------------

type DeclaredRef = { title: string; buyer_name: string | null; awarded_on: string | null; description: string | null; departments: string[] };

export function ReferencesStep() {
  const { state, reload } = useWizard();
  const imported = state.references.filter((r) => r.origin === "boamp_award");
  const [declared, setDeclared] = useState<DeclaredRef[]>(
    state.references
      .filter((r) => r.origin === "declared")
      .map((r) => ({
        title: r.title,
        buyer_name: r.buyer_name ?? null,
        awarded_on: r.awarded_on ?? null,
        description: r.description ?? null,
        departments: r.departments ?? [],
      })),
  );
  useAutosave(declared, (x) => ({ step: "references", data: { declared: x } }), declared.every((r) => r.title.trim()));
  const update = (i: number, patch: Partial<DeclaredRef>) => setDeclared((xs) => xs.map((r, j) => (j === i ? { ...r, ...patch } : r)));

  async function remove(id: string) {
    await settle(api.DELETE("/api/v1/companies/{company_id}/references/{reference_id}", { params: { path: { company_id: state.company_id, reference_id: id } } }));
    await reload();
  }

  return (
    <>
      <AwardSearch defaultName={state.identity.name} onImported={() => void reload()} />
      <SectionCard title={`Marchés remportés importés du BOAMP (${imported.length})`}>
        {imported.length ? (
          <ul className="divide-y divide-slate-100 text-sm">
            {imported.map((r) => (
              <li key={r.id} className="flex flex-wrap items-start justify-between gap-2 py-2">
                <div className="min-w-0">
                  <p className="font-medium text-slate-900">{r.title}</p>
                  <p className="text-slate-600">
                    {r.buyer_name ?? <Missing>Acheteur non renseigné</Missing>} · attribué le {formatDay(r.awarded_on)}{" "}
                    {r.source_url ? <ExternalLink href={r.source_url}>Avis</ExternalLink> : null}
                  </p>
                </div>
                <button type="button" className="text-sm text-rose-700 hover:underline" onClick={() => void remove(r.id)}>
                  Retirer
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-slate-600">Aucun pour l&apos;instant.</p>
        )}
      </SectionCard>
      <SectionCard title="Références déclarées" aside={<Badge tone="warning">Non vérifiées par une source officielle</Badge>}>
        {declared.map((r, i) => (
          <div key={i} className="space-y-3 rounded-md border border-slate-200 p-3">
            <div className="grid gap-3 sm:grid-cols-[1fr_1fr_10rem]">
              <Field label="Intitulé" required htmlFor={`ref-t-${i}`}>
                <input id={`ref-t-${i}`} className={INPUT} value={r.title} onChange={(e) => update(i, { title: e.target.value })} aria-invalid={!r.title.trim()} />
              </Field>
              <Field label="Client" htmlFor={`ref-b-${i}`}>
                <input id={`ref-b-${i}`} className={INPUT} value={r.buyer_name ?? ""} onChange={(e) => update(i, { buyer_name: textOrNull(e.target.value) })} />
              </Field>
              <Field label="Date" htmlFor={`ref-d-${i}`}>
                <input id={`ref-d-${i}`} type="date" className={INPUT} value={r.awarded_on ?? ""} onChange={(e) => update(i, { awarded_on: e.target.value || null })} />
              </Field>
            </div>
            <Field label="Description" htmlFor={`ref-desc-${i}`}>
              <textarea id={`ref-desc-${i}`} rows={2} className={INPUT} value={r.description ?? ""} onChange={(e) => update(i, { description: textOrNull(e.target.value) })} />
            </Field>
            <button type="button" className="text-sm text-rose-700 hover:underline" onClick={() => setDeclared((xs) => xs.filter((_, j) => j !== i))}>
              Retirer cette référence
            </button>
          </div>
        ))}
        <button
          type="button"
          className={BTN_SECONDARY}
          onClick={() => setDeclared((xs) => [...xs, { title: "", buyer_name: null, awarded_on: null, description: null, departments: [] }])}
        >
          + Déclarer une référence
        </button>
      </SectionCard>
    </>
  );
}

function AwardSearch({ defaultName, onImported }: { defaultName: string; onImported: () => void }) {
  const { state } = useWizard();
  const [name, setName] = useState(defaultName);
  const [results, setResults] = useState<AwardCandidate[] | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [problem, setProblem] = useState<Problem | null>(null);
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  async function search(e: FormEvent) {
    e.preventDefault();
    setPending(true);
    setProblem(null);
    setMessage(null);
    const res = await settle(
      api.GET("/api/v1/companies/{company_id}/award-candidates", { params: { path: { company_id: state.company_id }, query: { name } } }),
    );
    setPending(false);
    if (!res.ok) return setProblem(res.problem);
    setResults(res.data);
    setSelected([]);
  }

  async function importSelected() {
    setPending(true);
    const res = await settle(
      api.POST("/api/v1/companies/{company_id}/award-imports", { params: { path: { company_id: state.company_id } }, body: { name, idweb: selected } }),
    );
    setPending(false);
    if (!res.ok) return setProblem(res.problem);
    setMessage(`${res.data.imported} marché(s) importé(s).`);
    onImported();
  }

  return (
    <SectionCard title="Retrouver vos marchés remportés dans le BOAMP" aside={<Badge tone="info">Avis d&apos;attribution officiels</Badge>}>
      <form onSubmit={search} className="flex flex-wrap items-end gap-2">
        <div className="min-w-64 flex-1">
          <Field label="Nom tel qu'il apparaît comme titulaire" required htmlFor="award-name">
            <input id="award-name" className={INPUT} value={name} minLength={3} required onChange={(e) => setName(e.target.value)} />
          </Field>
        </div>
        <button type="submit" className={BTN_SECONDARY} disabled={pending || name.trim().length < 3}>
          {pending ? "Recherche…" : "Rechercher"}
        </button>
      </form>
      {problem ? <ProblemPanel problem={problem} context="BOAMP" /> : null}
      {message ? <p role="status" className="text-sm text-emerald-700">{message}</p> : null}
      {results ? (
        results.length ? (
          <>
            <p className="text-sm text-slate-600">
              {results.length} avis trouvés. Cochez uniquement ceux qui concernent votre entreprise (attention aux homonymes).
            </p>
            <ul className="max-h-80 divide-y divide-slate-100 overflow-y-auto text-sm">
              {results.map((r) => (
                <li key={r.idweb} className="py-2">
                  <label className="flex items-start gap-2">
                    <input
                      type="checkbox"
                      disabled={r.already_imported}
                      checked={r.already_imported || selected.includes(r.idweb)}
                      onChange={(e) => setSelected((s) => (e.target.checked ? [...s, r.idweb] : s.filter((x) => x !== r.idweb)))}
                    />
                    <span>
                      <span className="font-medium text-slate-900">{r.title}</span>
                      <span className="block text-slate-600">
                        {r.buyer_name ?? "Acheteur non renseigné"} · {formatDay(r.awarded_on)} · titulaire : {r.awardee_mentions.join(" ; ")}
                        {r.already_imported ? " · déjà importé" : ""}
                      </span>
                    </span>
                  </label>
                </li>
              ))}
            </ul>
            <button type="button" className={BTN_PRIMARY} disabled={!selected.length || pending} onClick={() => void importSelected()}>
              Importer {selected.length} avis
            </button>
          </>
        ) : (
          <p className="text-sm text-slate-600">Aucun avis d&apos;attribution BOAMP ne cite ce nom parmi les titulaires.</p>
        )
      ) : null}
    </SectionCard>
  );
}

// --- 9. Documents -----------------------------------------------------------------------

const DOC_KINDS = [
  ["kbis", "Extrait Kbis"],
  ["attestation_fiscale", "Attestation de régularité fiscale"],
  ["attestation_sociale", "Attestation de vigilance (URSSAF)"],
  ["assurance", "Attestation d'assurance"],
  ["certification", "Certification"],
  ["cv", "CV d'intervenant"],
  ["presentation", "Plaquette de présentation"],
  ["other", "Autre"],
] as const;

export function DocumentsStep() {
  const { state, reload } = useWizard();
  const [problem, setProblem] = useState<Problem | null>(null);
  const [pending, setPending] = useState(false);

  async function upload(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const data = new FormData(form);
    if (!data.get("expires_on")) data.delete("expires_on");
    if (!data.get("title")) data.delete("title");
    setPending(true);
    setProblem(null);
    try {
      // multipart : appel direct (même origine, cookie de session envoyé)
      const response = await fetch(`/api/v1/companies/${state.company_id}/documents`, { method: "POST", body: data, credentials: "same-origin" });
      if (!response.ok) setProblem(toProblem(await response.json().catch(() => null), response));
      else {
        form.reset();
        await reload();
      }
    } catch (err) {
      setProblem(toProblem(err instanceof Error ? err : new Error(String(err))));
    } finally {
      setPending(false);
    }
  }

  async function remove(id: string) {
    const res = await settle(api.DELETE("/api/v1/companies/{company_id}/documents/{document_id}", { params: { path: { company_id: state.company_id, document_id: id } } }));
    if (!res.ok) setProblem(res.problem);
    await reload();
  }

  return (
    <>
      <p className="rounded-md bg-sky-50 p-3 text-sm text-sky-950 ring-1 ring-sky-200">
        Étape facultative : vos recommandations ne dépendent pas de ces documents. Ils sont privés, stockés à part et réutilisés plus tard
        pour préparer vos dossiers de candidature.
      </p>
      <SectionCard title="Ajouter un document">
        <form onSubmit={upload} className="grid gap-3 sm:grid-cols-2">
          <Field label="Type" required htmlFor="doc-kind">
            <select id="doc-kind" name="kind" required className={INPUT}>
              {DOC_KINDS.map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Intitulé" htmlFor="doc-title">
            <input id="doc-title" name="title" maxLength={300} className={INPUT} />
          </Field>
          <Field label="Date d'expiration" htmlFor="doc-exp">
            <input id="doc-exp" name="expires_on" type="date" className={INPUT} />
          </Field>
          <Field label="Fichier" required htmlFor="doc-file" hint="PDF, PNG, JPEG, DOCX ou XLSX ; 10 Mo maximum.">
            <input id="doc-file" name="file" type="file" required accept=".pdf,.png,.jpg,.jpeg,.docx,.xlsx" className="text-sm" />
          </Field>
          <div className="sm:col-span-2">
            <button type="submit" className={BTN_PRIMARY} disabled={pending}>
              {pending ? "Envoi…" : "Téléverser"}
            </button>
          </div>
        </form>
        {problem ? <ProblemPanel problem={problem} context="Document refusé" /> : null}
      </SectionCard>
      <SectionCard title={`Documents enregistrés (${state.documents.length})`}>
        {state.documents.length ? (
          <ul className="divide-y divide-slate-100 text-sm">
            {state.documents.map((doc) => (
              <li key={doc.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <span className="min-w-0">
                  <span className="font-medium text-slate-900">{doc.title || doc.filename}</span>{" "}
                  <span className="text-slate-600">
                    · {DOC_KINDS.find(([v]) => v === doc.kind)?.[1] ?? doc.kind} · {Math.ceil(doc.size_bytes / 1024)} Ko
                  </span>{" "}
                  {doc.expired ? <Badge tone="danger">Expiré le {formatDay(doc.expires_on)}</Badge> : doc.expires_on ? <Badge>Expire le {formatDay(doc.expires_on)}</Badge> : null}
                </span>
                <span className="flex gap-3">
                  <a className="text-indigo-700 underline" href={`/api/v1/companies/${state.company_id}/documents/${doc.id}/content`}>
                    Télécharger
                  </a>
                  <button type="button" className="text-rose-700 hover:underline" onClick={() => void remove(doc.id)}>
                    Supprimer
                  </button>
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-slate-600">Aucun document.</p>
        )}
      </SectionCard>
    </>
  );
}

// --- 10. Récapitulatif ------------------------------------------------------------------

export function ReviewStep() {
  const { state, goTo } = useWizard();
  const router = useRouter();
  const c = state.completeness;
  const [problem, setProblem] = useState<Problem | null>(null);
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState<{ version: number; newVersion: boolean; job: string | null } | null>(null);
  const [run, setRun] = useState<string | null>(null);

  async function complete() {
    setPending(true);
    setProblem(null);
    const res = await settle(api.POST("/api/v1/companies/{company_id}/onboarding/complete", { params: { path: { company_id: state.company_id } } }));
    setPending(false);
    if (!res.ok) return setProblem(res.problem);
    setResult({ version: res.data.profile_version, newVersion: res.data.new_version, job: res.data.match_job_id ?? null });
    setRun(res.data.match_job_id ? "queued" : null);
  }

  // Suivi réel de l'exécution du matching déclenchée par la validation (toutes les secondes)
  const job = result?.job ?? null;
  const finished = run === "succeeded" || run === "failed";
  useEffect(() => {
    if (!job || finished) return;
    const t = setInterval(async () => {
      const res = await settle(api.GET("/api/v1/matches/{job_id}", { params: { path: { job_id: job } } }));
      if (res.ok) setRun(res.data.status);
      else setProblem(res.problem);
    }, 1000);
    return () => clearInterval(t);
  }, [job, finished]);

  return (
    <>
      <SectionCard title={`Profil complété à ${c.percent} %`}>
        <ul className="divide-y divide-slate-100 text-sm">
          {c.sections.map((s) => {
            const label = STEPS.find((x) => x.id === s.step)?.label ?? s.step;
            return (
              <li key={s.step} className="flex flex-wrap items-start justify-between gap-2 py-2">
                <div className="min-w-0 flex-1">
                  <button type="button" className="font-medium text-indigo-700 underline" onClick={() => goTo(s.step)}>
                    {label}
                  </button>{" "}
                  <span className="tabular-nums text-slate-600">
                    {s.filled}/{s.total}
                  </span>
                  <p className="text-xs text-slate-600">{s.impact}</p>
                </div>
                {s.filled === s.total ? <Badge tone="success">Complet</Badge> : <Badge tone="warning">À compléter</Badge>}
              </li>
            );
          })}
        </ul>
      </SectionCard>
      {c.missing_for_completion.length ? (
        <div role="alert" className="rounded-lg border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950">
          <p className="font-semibold">Minimum requis pour obtenir des recommandations :</p>
          <ul className="mt-1 list-disc pl-5">
            {c.missing_for_completion.map((m) => (
              <li key={m}>{m}</li>
            ))}
          </ul>
        </div>
      ) : (
        <p className="text-sm text-slate-700">
          Vous pouvez valider maintenant et compléter le reste plus tard depuis « Profil entreprise ». La validation enregistre une version
          de votre profil et recalcule vos recommandations si une donnée utilisée par le moteur a changé.
        </p>
      )}
      {problem ? <ProblemPanel problem={problem} context="Validation impossible" /> : null}
      <button type="button" className={BTN_PRIMARY} disabled={!c.can_complete || pending} onClick={() => void complete()}>
        {pending ? "Validation…" : state.completed_at ? "Enregistrer les modifications" : "Valider mon profil"}
      </button>
      {result ? (
        <div role="status" className="space-y-2 rounded-lg border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-950">
          <p>
            {result.newVersion ? `Version ${result.version} du profil enregistrée.` : `Aucun changement depuis la version ${result.version}.`}
          </p>
          {result.job ? (
            <p>
              Recalcul des recommandations :{" "}
              <strong>{run === "succeeded" ? "terminé" : run === "failed" ? "en échec" : "en cours…"}</strong>
            </p>
          ) : (
            <p>Aucune donnée utilisée par le moteur n&apos;a changé : les recommandations restent les mêmes.</p>
          )}
          {!result.job || run === "succeeded" ? (
            <Link
              href="/"
              className="inline-block font-medium text-indigo-700 underline"
              onClick={() => router.refresh()}
            >
              Voir mes recommandations
            </Link>
          ) : null}
        </div>
      ) : null}
    </>
  );
}
