"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import {
  api,
  settle,
  toProblem,
  type Problem,
  type Schemas,
} from "@/lib/api/client";
import { BTN_PRIMARY, BTN_SECONDARY } from "../actions";
import { Field, INPUT } from "../forms";
import { Badge, Card, CardTitle, ProblemPanel } from "../ui";

type Application = Schemas["ApplicationOut"];
type FileOut = Schemas["FileOut"];
type Requirement = Schemas["RequirementOut"];
type Matrix = Schemas["MatrixOut"];
type DocType = FileOut["doc_type"];
type Status = Requirement["status"];

export const DOC_TYPES: Record<DocType, string> = {
  reglement_consultation: "Règlement de consultation (RC)",
  cctp: "CCTP",
  ccap: "CCAP",
  acte_engagement: "Acte d'engagement",
  bpu: "Bordereau des prix unitaires (BPU)",
  dpgf: "DPGF",
  dqe: "DQE",
  annexe: "Annexe",
  modele_reponse: "Modèle de réponse / formulaire",
  autre: "Autre",
};
export const STATUS: Record<
  Status,
  { label: string; tone: "neutral" | "info" | "success" | "warning" | "danger" }
> = {
  identified: { label: "Identifiée", tone: "neutral" },
  information_available: { label: "Information disponible", tone: "success" },
  to_complete: { label: "À compléter", tone: "warning" },
  missing_document: { label: "Document manquant", tone: "danger" },
  to_verify: { label: "À vérifier", tone: "info" },
  prepared: { label: "Préparée", tone: "success" },
  validated: { label: "Validée", tone: "success" },
};
const KIND_TITLES: Record<Requirement["kind"], string> = {
  piece: "Pièces demandées",
  plan: "Plan imposé",
  constraint: "Contraintes de présentation",
  criterion: "Critères de jugement",
};
const APP_STATUS: Record<string, string> = {
  created: "Dossier créé",
  documents_imported: "Documents importés",
  analyzing: "Analyse en cours",
  requirements_extracted: "Exigences extraites",
  missing_information: "Informations manquantes",
  ready_for_generation: "Prêt pour la génération",
};

export function BidWorkspace({
  application,
  initialFiles,
  initialRequirements,
  initialMatrix,
}: {
  application: Application;
  initialFiles: FileOut[];
  initialRequirements: Requirement[];
  initialMatrix: Matrix;
}) {
  const router = useRouter();
  const id = application.id;
  const [files, setFiles] = useState(initialFiles);
  const [requirements, setRequirements] = useState(initialRequirements);
  const [matrix, setMatrix] = useState(initialMatrix);
  const [problem, setProblem] = useState<Problem | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  async function reload() {
    const [f, r, m] = await Promise.all([
      settle(
        api.GET("/api/v1/applications/{application_id}/documents", {
          params: { path: { application_id: id } },
        }),
      ),
      settle(
        api.GET("/api/v1/applications/{application_id}/requirements", {
          params: { path: { application_id: id } },
        }),
      ),
      settle(
        api.GET("/api/v1/applications/{application_id}/compliance", {
          params: { path: { application_id: id } },
        }),
      ),
    ]);
    if (f.ok) setFiles(f.data);
    if (r.ok) setRequirements(r.data);
    if (m.ok) setMatrix(m.data);
    router.refresh();
  }

  // Une pièce validée ou repassée en brouillon change la matrice (événement du panneau de production)
  useEffect(() => {
    const refresh = () => {
      void settle(
        api.GET("/api/v1/applications/{application_id}/compliance", {
          params: { path: { application_id: id } },
        }),
      ).then((m) => {
        if (m.ok) setMatrix(m.data);
      });
    };
    window.addEventListener("bid:pieces-changed", refresh);
    return () => window.removeEventListener("bid:pieces-changed", refresh);
  }, [id]);

  async function upload(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const data = new FormData(form);
    setBusy("upload");
    setProblem(null);
    setNotice(null);
    try {
      const response = await fetch(`/api/v1/applications/${id}/documents`, {
        method: "POST",
        body: data,
        credentials: "same-origin",
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) setProblem(toProblem(body, response));
      else {
        const parts = [`${body.files.length} fichier(s) importé(s)`];
        if (body.duplicates.length)
          parts.push(`${body.duplicates.length} déjà présent(s)`);
        if (body.skipped.length)
          parts.push(`écartés : ${body.skipped.join(" ; ")}`);
        setNotice(parts.join(" · "));
        form.reset();
        await reload();
      }
    } catch (err) {
      setProblem(
        toProblem(err instanceof Error ? err : new Error(String(err))),
      );
    } finally {
      setBusy(null);
    }
  }

  async function analyze() {
    setBusy("analyze");
    setProblem(null);
    const res = await settle(
      api.POST("/api/v1/applications/{application_id}/analyze", {
        params: { path: { application_id: id } },
      }),
    );
    setBusy(null);
    if (!res.ok) return setProblem(res.problem);
    setNotice(
      `${res.data.extracted} exigence(s) extraite(s) ; ${res.data.kept} conservée(s) (validées ou modifiées par vous).`,
    );
    await reload();
  }

  async function setType(fileId: string, docType: DocType) {
    const res = await settle(
      api.PATCH("/api/v1/applications/{application_id}/documents/{file_id}", {
        params: { path: { application_id: id, file_id: fileId } },
        body: { doc_type: docType },
      }),
    );
    if (!res.ok) return setProblem(res.problem);
    setFiles((xs) => xs.map((f) => (f.id === fileId ? res.data : f)));
  }

  async function removeFile(fileId: string) {
    const res = await settle(
      api.DELETE("/api/v1/applications/{application_id}/documents/{file_id}", {
        params: { path: { application_id: id, file_id: fileId } },
      }),
    );
    if (!res.ok) return setProblem(res.problem);
    await reload();
  }

  async function patch(req: Requirement, body: Schemas["RequirementPatch"]) {
    const res = await settle(
      api.PATCH(
        "/api/v1/applications/{application_id}/requirements/{requirement_id}",
        {
          params: { path: { application_id: id, requirement_id: req.id } },
          body,
        },
      ),
    );
    if (!res.ok) return setProblem(res.problem);
    await reload();
  }

  const byKind = (kind: Requirement["kind"]) =>
    requirements.filter((r) => r.kind === kind && !r.rejected);
  const rejected = requirements.filter((r) => r.rejected);

  return (
    <div className="space-y-6">
      <p className="flex flex-wrap items-center gap-2 text-sm">
        <Badge tone="info">
          {APP_STATUS[application.status] ?? application.status}
        </Badge>
        <span className="text-slate-600">
          {application.files} document(s) · {application.requirements}{" "}
          exigence(s), dont {application.validated} validée(s)
          {application.analysis_method
            ? ` · méthode d'extraction ${application.analysis_method}`
            : ""}
        </span>
      </p>
      {problem ? (
        <ProblemPanel problem={problem} context="Action impossible" />
      ) : null}
      {notice ? (
        <p
          role="status"
          className="rounded-md bg-emerald-50 p-3 text-sm text-emerald-950 ring-1 ring-emerald-200"
        >
          {notice}
        </p>
      ) : null}

      <Card>
        <CardTitle>1. Documents de la consultation</CardTitle>
        <p className="mb-3 text-sm text-slate-600">
          Importez les fichiers du DCE (PDF, Word, Excel, texte) ou
          l&apos;archive ZIP téléchargée sur le profil d&apos;acheteur. Les
          originaux sont conservés tels quels et restent privés ; le type de
          chaque pièce est proposé, à confirmer.
        </p>
        <form onSubmit={upload} className="flex flex-wrap items-end gap-3">
          <Field label="Fichiers" required htmlFor="dce-files">
            <input
              id="dce-files"
              name="files"
              type="file"
              multiple
              required
              accept=".pdf,.doc,.docx,.xlsx,.txt,.zip"
              className="text-sm"
            />
          </Field>
          <button
            type="submit"
            className={BTN_PRIMARY}
            disabled={busy !== null}
          >
            {busy === "upload" ? "Import…" : "Importer"}
          </button>
        </form>
        {files.length ? (
          <ul className="mt-4 divide-y divide-slate-100 text-sm">
            {files.map((f) => (
              <li
                key={f.id}
                className="flex flex-wrap items-center justify-between gap-2 py-2"
              >
                <div className="min-w-0">
                  <a
                    href={`/api/v1/applications/${id}/documents/${f.id}/content`}
                    className="font-medium text-indigo-700 underline"
                  >
                    {f.filename}
                  </a>{" "}
                  <span className="text-xs text-slate-500">
                    {f.format} · {Math.ceil(f.size_bytes / 1024)} Ko
                    {f.archive_path ? ` · depuis ${f.archive_path}` : ""}
                  </span>
                  {!f.readable ? (
                    <Badge tone="danger">Non exploitable</Badge>
                  ) : null}
                  {f.issues.map((issue) => (
                    <p key={issue} className="text-xs text-amber-800">
                      {issue}
                    </p>
                  ))}
                </div>
                <div className="flex items-center gap-2">
                  <select
                    aria-label={`Type de ${f.filename}`}
                    className={`${INPUT} w-64`}
                    value={f.doc_type}
                    onChange={(e) =>
                      void setType(f.id, e.target.value as DocType)
                    }
                  >
                    {Object.entries(DOC_TYPES).map(([value, label]) => (
                      <option key={value} value={value}>
                        {label}
                      </option>
                    ))}
                  </select>
                  <span
                    className="text-xs text-slate-500"
                    title="Confiance du classement automatique"
                  >
                    {f.doc_type_method === "human"
                      ? "confirmé"
                      : `${Math.round(f.doc_type_confidence * 100)} %`}
                  </span>
                  <button
                    type="button"
                    className="text-xs text-rose-700 underline"
                    onClick={() => void removeFile(f.id)}
                  >
                    Retirer
                  </button>
                </div>
              </li>
            ))}
          </ul>
        ) : null}
      </Card>

      <Card>
        <CardTitle>2. Analyse des exigences</CardTitle>
        <p className="mb-3 text-sm text-slate-600">
          Extraction par règles : pièces demandées, plan imposé, contraintes de
          présentation, critères (pondération seulement si le document la
          donne). Chaque exigence cite son extrait ; rien n&apos;est fiable tant
          que vous ne l&apos;avez pas validé. Relancer l&apos;analyse ne touche
          pas à ce que vous avez validé ou modifié.
        </p>
        <button
          type="button"
          className={BTN_PRIMARY}
          disabled={busy !== null || !files.length}
          onClick={() => void analyze()}
        >
          {busy === "analyze"
            ? "Analyse…"
            : requirements.length
              ? "Relancer l'analyse"
              : "Analyser les documents"}
        </button>
      </Card>

      {(["piece", "plan", "constraint", "criterion"] as const).map((kind) =>
        byKind(kind).length ? (
          <Card key={kind}>
            <CardTitle>{KIND_TITLES[kind]}</CardTitle>
            <ul className="divide-y divide-slate-100 text-sm">
              {byKind(kind).map((r) => (
                <RequirementRow
                  key={r.id}
                  req={r}
                  onPatch={(body) => void patch(r, body)}
                />
              ))}
            </ul>
          </Card>
        ) : null,
      )}

      <ManualRequirement applicationId={id} onCreated={() => void reload()} />

      <Card>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <CardTitle>3. Matrice de conformité</CardTitle>
          <a
            className={BTN_SECONDARY}
            href={`/api/v1/applications/${id}/compliance.xlsx`}
          >
            Exporter (Excel)
          </a>
        </div>
        <p className="mb-2 flex flex-wrap gap-2 text-sm">
          {Object.entries(matrix.summary).map(([status, n]) => (
            <Badge
              key={status}
              tone={STATUS[status as Status]?.tone ?? "neutral"}
            >
              {STATUS[status as Status]?.label ?? status} : {n}
            </Badge>
          ))}
          {matrix.blocking ? (
            <Badge tone="danger">
              {matrix.blocking} pièce(s) obligatoire(s) bloquante(s)
            </Badge>
          ) : null}
        </p>
        {matrix.rows.length ? (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="py-2 pr-3">Code</th>
                  <th className="py-2 pr-3">Exigence</th>
                  <th className="py-2 pr-3">Statut</th>
                  <th className="py-2">Justification</th>
                </tr>
              </thead>
              <tbody>
                {matrix.rows.map((row) => (
                  <tr
                    key={row.requirement.id}
                    className="border-b border-slate-100 align-top"
                  >
                    <td className="py-2 pr-3 font-mono text-xs">
                      {row.requirement.code}
                    </td>
                    <td className="py-2 pr-3">
                      {row.requirement.description}
                      {row.requirement.mandatory ? (
                        <span className="text-rose-700"> *</span>
                      ) : null}
                    </td>
                    <td className="py-2 pr-3">
                      <Badge tone={STATUS[row.status].tone}>
                        {STATUS[row.status].label}
                      </Badge>
                    </td>
                    <td className="py-2 text-slate-700">
                      {row.evidence}
                      {row.status === "missing_document" ? (
                        <>
                          {" "}
                          <Link
                            href="/onboarding?etape=documents"
                            className="font-medium text-sky-700 underline"
                          >
                            Ajouter dans mes documents
                          </Link>
                        </>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-2 text-xs text-slate-500">
              * obligatoire selon le document. La matrice aide à préparer le
              dossier ; elle ne garantit pas sa conformité.
            </p>
          </div>
        ) : (
          <p className="text-sm text-slate-600">
            Analysez les documents pour remplir la matrice.
          </p>
        )}
      </Card>

      {rejected.length ? (
        <details className="text-sm text-slate-600">
          <summary className="cursor-pointer">
            {rejected.length} exigence(s) écartée(s) par vous
          </summary>
          <ul className="mt-2 space-y-1">
            {rejected.map((r) => (
              <li key={r.id}>
                {r.code} · {r.description}{" "}
                <button
                  type="button"
                  className="underline"
                  onClick={() => void patch(r, { rejected: false })}
                >
                  Rétablir
                </button>
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </div>
  );
}

function RequirementRow({
  req,
  onPatch,
}: {
  req: Requirement;
  onPatch: (body: Schemas["RequirementPatch"]) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(req.description);
  return (
    <li className="space-y-1.5 py-2">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 flex-1">
          <span className="mr-2 font-mono text-xs text-slate-500">
            {req.code}
          </span>
          {editing ? (
            <span className="inline-flex flex-wrap gap-2">
              <input
                className={`${INPUT} w-96`}
                value={text}
                onChange={(e) => setText(e.target.value)}
                aria-label="Description"
              />
              <button
                type="button"
                className={BTN_SECONDARY}
                onClick={() => (
                  onPatch({ description: text }),
                  setEditing(false)
                )}
              >
                Enregistrer
              </button>
            </span>
          ) : (
            <span className="font-medium text-slate-900">
              {req.description}
            </span>
          )}{" "}
          {req.mandatory ? (
            <Badge tone="warning">Obligatoire</Badge>
          ) : (
            <Badge>Facultatif</Badge>
          )}{" "}
          {req.validated ? (
            <Badge tone="success">Validée</Badge>
          ) : (
            <Badge tone="neutral">
              À valider · {Math.round(req.confidence * 100)} %
            </Badge>
          )}
          {req.method === "human" ? <Badge tone="info">Saisie</Badge> : null}
          {req.kind === "criterion" && req.data.weight != null ? (
            <Badge tone="info">
              {String(req.data.weight)} {String(req.data.unit)}
            </Badge>
          ) : null}
        </div>
        <div className="flex flex-wrap gap-2 text-xs">
          {!req.validated ? (
            <button
              type="button"
              className="text-emerald-700 underline"
              onClick={() => onPatch({ validated: true })}
            >
              Valider
            </button>
          ) : null}
          <button
            type="button"
            className="text-slate-700 underline"
            onClick={() => setEditing((v) => !v)}
          >
            Corriger
          </button>
          <button
            type="button"
            className="text-slate-700 underline"
            onClick={() => onPatch({ mandatory: !req.mandatory })}
          >
            {req.mandatory ? "Rendre facultative" : "Rendre obligatoire"}
          </button>
          <button
            type="button"
            className="text-rose-700 underline"
            onClick={() => onPatch({ rejected: true })}
          >
            Écarter
          </button>
        </div>
      </div>
      {req.kind === "plan" && Array.isArray(req.data.sections) ? (
        <ol className="ml-6 list-decimal text-slate-700">
          {(req.data.sections as { number: string; title: string }[]).map(
            (s) => (
              <li key={`${s.number}-${s.title}`}>{s.title}</li>
            ),
          )}
        </ol>
      ) : null}
      {req.excerpt ? (
        <details className="text-xs text-slate-600">
          <summary className="cursor-pointer">
            Source : {req.source_name}
            {req.source_page ? `, page ${req.source_page}` : ""}
            {req.source_section ? `, « ${req.source_section} »` : ""}
          </summary>
          <blockquote className="mt-1 whitespace-pre-line border-l-4 border-amber-400 bg-amber-50 px-2 py-1 text-slate-800">
            {req.excerpt}
          </blockquote>
        </details>
      ) : null}
    </li>
  );
}

function ManualRequirement({
  applicationId,
  onCreated,
}: {
  applicationId: string;
  onCreated: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [problem, setProblem] = useState<Problem | null>(null);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    const res = await settle(
      api.POST("/api/v1/applications/{application_id}/requirements", {
        params: { path: { application_id: applicationId } },
        body: {
          kind: "piece",
          category: data.get(
            "category",
          ) as Schemas["RequirementCreate"]["category"],
          description: String(data.get("description")),
          mandatory: data.get("mandatory") === "on",
        },
      }),
    );
    if (!res.ok) return setProblem(res.problem);
    setOpen(false);
    onCreated();
  }

  if (!open) {
    return (
      <button
        type="button"
        className={BTN_SECONDARY}
        onClick={() => setOpen(true)}
      >
        + Ajouter une exigence oubliée
      </button>
    );
  }
  return (
    <Card>
      <CardTitle>Ajouter une exigence</CardTitle>
      <form
        onSubmit={submit}
        className="grid gap-3 sm:grid-cols-[12rem_1fr_auto_auto] sm:items-end"
      >
        <Field label="Catégorie" required htmlFor="req-cat">
          <select id="req-cat" name="category" className={INPUT}>
            <option value="administrative">Administrative</option>
            <option value="technical">Technique</option>
            <option value="financial">Financière</option>
            <option value="presentation">Présentation</option>
          </select>
        </Field>
        <Field label="Exigence" required htmlFor="req-desc">
          <input
            id="req-desc"
            name="description"
            required
            maxLength={2000}
            className={INPUT}
          />
        </Field>
        <label className="flex items-center gap-1 pb-2 text-sm">
          <input type="checkbox" name="mandatory" defaultChecked /> Obligatoire
        </label>
        <button type="submit" className={BTN_PRIMARY}>
          Ajouter
        </button>
      </form>
      {problem ? <ProblemPanel problem={problem} /> : null}
    </Card>
  );
}
