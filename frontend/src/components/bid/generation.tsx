"use client";

import { useRef, useState } from "react";
import { api, settle, type Problem, type Schemas } from "@/lib/api/client";
import { BTN_PRIMARY, BTN_SECONDARY } from "../actions";
import { INPUT } from "../forms";
import { Badge, Card, CardTitle, ProblemPanel } from "../ui";

type Templates = Schemas["TemplatesOut"];
type Piece = Schemas["PieceOut"];
type Generated = Schemas["GeneratedOut"];
type Checks = Schemas["ChecksOut"];
type ExportOut = Schemas["ExportOut"];
type Tone = "neutral" | "info" | "success" | "warning" | "danger";

const MODES: Record<
  Piece["mode"],
  { label: string; tone: Tone; help: string }
> = {
  imposed_file: {
    label: "Modèle imposé",
    tone: "info",
    help: "Le fichier fourni est rempli tel quel, sans changer sa mise en page.",
  },
  imposed_plan: {
    label: "Plan imposé",
    tone: "info",
    help: "Les parties demandées par le règlement sont reprises à l'identique.",
  },
  template: {
    label: "Trame TenderGraph",
    tone: "neutral",
    help: "Rien n'est imposé : une trame modifiable est proposée.",
  },
  blocked: {
    label: "Bloqué",
    tone: "danger",
    help: "Il manque le fichier d'origine : l'assistant ne le recrée pas.",
  },
};
const OUTCOMES: Record<
  Schemas["CheckOut"]["outcome"],
  { label: string; tone: Tone }
> = {
  passed: { label: "Vérifié", tone: "success" },
  failed: { label: "Non conforme", tone: "danger" },
  not_verifiable: { label: "Non vérifiable", tone: "warning" },
  needs_human: { label: "À vérifier par vous", tone: "warning" },
};
const FIELD_STATUS: Record<string, { label: string; tone: Tone }> = {
  filled: { label: "Rempli (profil)", tone: "success" },
  manual: { label: "Saisi par vous", tone: "success" },
  missing: { label: "À compléter", tone: "warning" },
  never: { label: "Jamais rempli par l'outil", tone: "neutral" },
  unmapped: { label: "Non reconnu", tone: "neutral" },
};
const ORIGINS: Record<string, string> = {
  generated: "Générée",
  regenerated: "Régénérée",
  filled: "Modèle rempli",
  human_edit: "Corrigée par vous",
};

export function GenerationPanel({
  applicationId,
  initialTemplates,
  initialDocuments,
  initialExports,
}: {
  applicationId: string;
  initialTemplates: Templates;
  initialDocuments: Generated[];
  initialExports: ExportOut[];
}) {
  const id = applicationId;
  const path = { params: { path: { application_id: id } } };
  const [templates, setTemplates] = useState(initialTemplates);
  const [documents, setDocuments] = useState(initialDocuments);
  const [exports, setExports] = useState(initialExports);
  const [open, setOpen] = useState<string | null>(
    initialDocuments[0]?.id ?? null,
  );
  const [choice, setChoice] = useState<Record<string, string>>({});
  const [checks, setChecks] = useState<Checks | null>(null);
  const [problem, setProblem] = useState<Problem | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  async function reload() {
    const [t, d, e] = await Promise.all([
      settle(api.GET("/api/v1/applications/{application_id}/templates", path)),
      settle(
        api.GET(
          "/api/v1/applications/{application_id}/generated-documents",
          path,
        ),
      ),
      settle(api.GET("/api/v1/applications/{application_id}/exports", path)),
    ]);
    if (t.ok) setTemplates(t.data);
    if (d.ok) setDocuments(d.data);
    if (e.ok) setExports(e.data);
    const failed = [t, d, e].find((r) => !r.ok);
    if (failed && !failed.ok) setProblem(failed.problem); // affichage possiblement périmé : le dire
    window.dispatchEvent(new Event("bid:pieces-changed"));
  }

  function replace(doc: Generated) {
    setDocuments((xs) =>
      xs.some((x) => x.id === doc.id)
        ? xs.map((x) => (x.id === doc.id ? doc : x))
        : [...xs, doc],
    );
    setChecks(null);
  }

  async function run<T>(
    key: string,
    call: () => Promise<
      { ok: true; data: T } | { ok: false; problem: Problem }
    >,
    then?: (data: T) => void,
  ) {
    setBusy(key);
    setProblem(null);
    const res = await call();
    setBusy(null);
    if (!res.ok) return setProblem(res.problem);
    then?.(res.data);
  }

  const generate = (piece: Piece) =>
    run(
      `gen:${piece.piece}`,
      () =>
        settle(
          api.POST("/api/v1/applications/{application_id}/generate", {
            ...path,
            body: {
              piece: piece.piece,
              overwrite_human: false,
              template_code:
                piece.mode === "template"
                  ? (choice[piece.piece] ?? piece.template_code)
                  : null,
            },
          }),
        ),
      async (doc) => {
        replace(doc);
        show(doc.id);
        await reload();
      },
    );

  const patchDoc = (
    doc: Generated,
    body: Schemas["GeneratedPatch"],
    key = `patch:${doc.id}`,
  ) =>
    run(
      key,
      () =>
        settle(
          api.PATCH(
            "/api/v1/applications/{application_id}/generated-documents/{document_id}",
            {
              params: { path: { application_id: id, document_id: doc.id } },
              body,
            },
          ),
        ),
      async (updated) => {
        replace(updated);
        await reload();
      },
    );

  const validateAll = () =>
    run(
      "validate",
      () =>
        settle(
          api.POST("/api/v1/applications/{application_id}/validate", path),
        ),
      setChecks,
    );

  const exportZip = (kind: "submission" | "internal", draft = false) =>
    run(
      `export:${kind}:${draft}`,
      () =>
        settle(
          api.POST("/api/v1/applications/{application_id}/export", {
            ...path,
            body: { kind, draft },
          }),
        ),
      (out) => {
        setExports((xs) => [out, ...xs]);
        window.location.assign(out.download_url);
      },
    );

  const current = documents.find((d) => d.id === open) ?? null;
  // L'éditeur s'affiche sous la liste : sans défilement, « Ouvrir » semblait sans effet
  const editorRef = useRef<HTMLDivElement>(null);
  const show = (documentId: string) => {
    setOpen(documentId);
    requestAnimationFrame(() =>
      editorRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }),
    );
  };

  return (
    <div className="mt-6 space-y-6">
      {problem ? <ProblemPanel problem={problem} /> : null}

      <Card>
        <CardTitle>Pièces à produire</CardTitle>
        <p className="mb-3 text-sm text-slate-600">
          Pour chaque pièce, l&apos;assistant choisit le mode dans cet ordre :
          modèle imposé, puis plan imposé, puis trame. Il ne signe rien,
          n&apos;invente aucun prix et laisse « À COMPLÉTER » ce qu&apos;il ne
          sait pas.
        </p>
        {templates.pieces.length ? (
          <ul className="divide-y divide-slate-100">
            {templates.pieces.map((p) => (
              <li
                key={p.piece}
                className="flex flex-wrap items-start gap-3 py-3"
              >
                <div className="min-w-64 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium">{p.label}</span>
                    <Badge tone={MODES[p.mode].tone}>
                      {MODES[p.mode].label}
                    </Badge>
                    {p.document_status ? (
                      <Badge
                        tone={
                          p.document_status === "validated"
                            ? "success"
                            : "neutral"
                        }
                      >
                        {p.document_status === "validated"
                          ? "Validée"
                          : "Brouillon"}{" "}
                        · v{p.document_version}
                      </Badge>
                    ) : null}
                    {p.max_pages ? (
                      <span className="text-xs text-slate-500">
                        {p.max_pages} pages au plus
                      </span>
                    ) : null}
                  </div>
                  <p className="text-sm text-slate-700">{p.reason}</p>
                  {p.obligation ? (
                    <p className="text-xs text-slate-500">
                      Exigé par {p.obligation}
                    </p>
                  ) : null}
                  {p.mode === "imposed_plan" && p.plan.length ? (
                    <ol className="mt-1 list-inside text-xs text-slate-600">
                      {p.plan.map((s, i) => (
                        <li key={i}>
                          {String(s.number ?? "")} {String(s.title)}
                        </li>
                      ))}
                    </ol>
                  ) : null}
                </div>
                {p.mode === "template" ? (
                  <label className="text-sm">
                    <span className="sr-only">Trame pour {p.label}</span>
                    <select
                      className={INPUT}
                      value={choice[p.piece] ?? p.template_code ?? ""}
                      onChange={(e) =>
                        setChoice((c) => ({ ...c, [p.piece]: e.target.value }))
                      }
                    >
                      {templates.library.map((t) => (
                        <option key={t.code} value={t.code}>
                          {t.title}
                        </option>
                      ))}
                    </select>
                  </label>
                ) : null}
                {p.mode !== "blocked" ? (
                  <button
                    type="button"
                    className={BTN_PRIMARY}
                    disabled={busy !== null}
                    onClick={() => void generate(p)}
                  >
                    {busy === `gen:${p.piece}`
                      ? "Préparation…"
                      : p.document_id
                        ? "Régénérer"
                        : "Préparer"}
                  </button>
                ) : null}
                {p.document_id ? (
                  <button
                    type="button"
                    className={BTN_SECONDARY}
                    aria-pressed={open === p.document_id}
                    onClick={() => show(p.document_id!)}
                  >
                    {open === p.document_id ? "Ouverte ↓" : "Ouvrir"}
                  </button>
                ) : null}
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-slate-600">
            Analysez les documents du DCE pour savoir quelles pièces préparer.
          </p>
        )}
      </Card>

      <div ref={editorRef} className="scroll-mt-4">
        {current ? (
          <DocumentEditor
            key={`${current.id}:${current.current_version}`}
            applicationId={id}
            doc={current}
            busy={busy}
            onPatch={patchDoc}
          />
        ) : null}
      </div>

      <Card>
        <CardTitle>Contrôles avant dépôt</CardTitle>
        <p className="mb-3 text-sm text-slate-600">
          Les contrôles aident à repérer un oubli ; ils ne garantissent ni la
          conformité ni la recevabilité du dossier.
        </p>
        <button
          type="button"
          className={BTN_SECONDARY}
          disabled={busy !== null}
          onClick={() => void validateAll()}
        >
          {busy === "validate" ? "Contrôle…" : "Lancer les contrôles"}
        </button>
        {checks ? (
          <div className="mt-3">
            <p className="mb-2 text-sm">
              {checks.ready ? (
                <Badge tone="success">Aucun point bloquant</Badge>
              ) : (
                <Badge tone="danger">
                  {checks.summary.blocking} point(s) bloquant(s)
                </Badge>
              )}{" "}
              <span className="text-slate-600">
                {checks.summary.passed} vérifié(s) · {checks.summary.failed} non
                conforme(s) · {checks.summary.not_verifiable} non vérifiable(s)
                · {checks.summary.needs_human} à vérifier par vous
              </span>
            </p>
            <ul className="divide-y divide-slate-100 text-sm">
              {checks.checks.map((c) => (
                <li
                  key={c.id}
                  className="flex flex-wrap items-start gap-2 py-2"
                >
                  <Badge tone={OUTCOMES[c.outcome].tone}>
                    {OUTCOMES[c.outcome].label}
                  </Badge>
                  {c.blocking ? <Badge tone="danger">Bloquant</Badge> : null}
                  <span className="flex-1">
                    {c.label}
                    {c.detail ? (
                      <span className="block text-xs text-slate-500">
                        {c.detail}
                      </span>
                    ) : null}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </Card>

      <Card>
        <CardTitle>Export</CardTitle>
        <p className="mb-3 text-sm text-slate-600">
          Le dossier « prêt au dépôt » ne contient que les pièces à déposer ; il
          est refusé tant qu&apos;un contrôle bloque. Le brouillon, nommé comme
          tel, reste possible. Le dossier interne ajoute le DCE, la matrice, les
          contrôles et l&apos;historique. Le lien de téléchargement vaut 15
          minutes ; le dépôt se fait par vous sur la plateforme de
          l&apos;acheteur.
        </p>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            className={BTN_PRIMARY}
            disabled={busy !== null}
            onClick={() => void exportZip("submission")}
          >
            Dossier prêt au dépôt
          </button>
          <button
            type="button"
            className={BTN_SECONDARY}
            disabled={busy !== null}
            onClick={() => void exportZip("submission", true)}
          >
            Brouillon du dossier
          </button>
          <button
            type="button"
            className={BTN_SECONDARY}
            disabled={busy !== null}
            onClick={() => void exportZip("internal")}
          >
            Dossier interne
          </button>
        </div>
        {exports.length ? (
          <ul className="mt-3 space-y-1 text-sm text-slate-700">
            {exports.map((e) => (
              <li key={e.id}>
                <a className="underline" href={e.download_url}>
                  {e.filename}
                </a>{" "}
                <span className="text-xs text-slate-500">
                  {new Date(e.created_at).toLocaleString("fr-FR")} ·{" "}
                  {Math.ceil(e.size_bytes / 1024)} Ko
                </span>
              </li>
            ))}
          </ul>
        ) : null}
      </Card>
    </div>
  );
}

function DocumentEditor({
  applicationId,
  doc,
  busy,
  onPatch,
}: {
  applicationId: string;
  doc: Generated;
  busy: string | null;
  onPatch: (
    doc: Generated,
    body: Schemas["GeneratedPatch"],
    key?: string,
  ) => Promise<void>;
}) {
  const [texts, setTexts] = useState<Record<string, string>>(() =>
    Object.fromEntries(doc.sections.map((s) => [s.id, s.content])),
  );
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      doc.mapping.map((m) => [
        String(m.id),
        m.value == null ? "" : String(m.value),
      ]),
    ),
  );
  const base = `/api/v1/applications/${applicationId}/generated-documents/${doc.id}/content`;
  const changedSections = doc.sections
    .filter((s) => texts[s.id] !== s.content)
    .map((s) => ({ id: s.id, content: texts[s.id] }));
  const changedValues = Object.fromEntries(
    doc.mapping
      .filter(
        (m) =>
          m.status !== "never" &&
          values[String(m.id)] !== (m.value == null ? "" : String(m.value)),
      )
      .map((m) => {
        const raw = values[String(m.id)].trim();
        return [
          String(m.id),
          raw === "" ? null : m.kind === "price" ? parsePrice(raw) : raw,
        ];
      }),
  );
  const dirty =
    changedSections.length > 0 || Object.keys(changedValues).length > 0;
  const failed = doc.fidelity.filter((c) => c.outcome === "failed");

  return (
    <Card>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <CardTitle>{doc.name}</CardTitle>
        <Badge tone={doc.status === "validated" ? "success" : "neutral"}>
          {doc.status === "validated" ? "Validée" : "Brouillon"}
        </Badge>
        <span className="text-xs text-slate-500">
          v{doc.current_version} · {doc.format}
          {doc.page_count != null ? ` · ${doc.page_count} page(s)` : ""}
          {doc.template_ref
            ? ` · ${doc.template_ref.startsWith("file:") ? `modèle « ${doc.template_ref.slice(5)} »` : `trame ${doc.template_ref}`}`
            : ""}
        </span>
      </div>
      <p className="mb-3 text-sm">
        {doc.remaining > 0 ? (
          <Badge tone="warning">{doc.remaining} champ(s) à compléter</Badge>
        ) : (
          <Badge tone="success">Aucun champ à compléter</Badge>
        )}{" "}
        <a className="underline" href={base}>
          Télécharger ({doc.format})
        </a>
        {doc.format === "DOCX" ? (
          <>
            {" · "}
            <a
              className="underline"
              href={`${base}?pdf=true`}
              target="_blank"
              rel="noreferrer"
            >
              Aperçu PDF
            </a>
          </>
        ) : null}
      </p>

      {doc.sections.length ? (
        <div className="space-y-4">
          {doc.sections.map((s) => (
            <div key={s.id}>
              <label
                className="block text-sm font-medium"
                htmlFor={`sec-${s.id}`}
              >
                {s.number ? `${s.number} ` : ""}
                {s.title}{" "}
                <span className="text-xs font-normal text-slate-500">
                  {s.origin === "generated"
                    ? "rédigée par l'assistant"
                    : "corrigée par vous"}
                </span>
              </label>
              <textarea
                id={`sec-${s.id}`}
                className={`${INPUT} mt-1 min-h-32 w-full font-mono text-xs`}
                value={texts[s.id] ?? ""}
                onChange={(e) =>
                  setTexts((t) => ({ ...t, [s.id]: e.target.value }))
                }
              />
              {s.sources?.length ? (
                <p className="text-xs text-slate-500">
                  {s.origin === "generated"
                    ? "Sources"
                    : "Sources de la version rédigée par l'assistant"}{" "}
                  :{" "}
                  {s.sources
                    ?.map((src) => String(src.document_name ?? src.document_id))
                    .join(" ; ")}
                </p>
              ) : null}
            </div>
          ))}
        </div>
      ) : null}

      {doc.mapping.length ? (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-slate-200 text-xs uppercase text-slate-500">
                <th className="py-2 pr-3">Zone du modèle</th>
                <th className="py-2 pr-3">Valeur</th>
                <th className="py-2 pr-3">Statut</th>
                <th className="py-2">Source</th>
              </tr>
            </thead>
            <tbody>
              {doc.mapping.map((m) => {
                const key = String(m.id);
                const status =
                  FIELD_STATUS[String(m.status)] ?? FIELD_STATUS.unmapped;
                return (
                  <tr key={key} className="border-b border-slate-100 align-top">
                    <td className="py-2 pr-3">
                      {String(m.label)}
                      {m.quantity ? (
                        <span className="block text-xs text-slate-500">
                          Quantité : {String(m.quantity)}
                        </span>
                      ) : null}
                    </td>
                    <td className="py-2 pr-3">
                      {m.status === "never" ? (
                        <span className="text-xs text-slate-500">
                          À remplir par une personne habilitée
                        </span>
                      ) : (
                        <input
                          aria-label={`Valeur pour ${String(m.label)}`}
                          className={`${INPUT} w-56`}
                          inputMode={m.kind === "price" ? "decimal" : undefined}
                          placeholder={
                            m.kind === "price" || m.key === "price"
                              ? "Prix HT en euros"
                              : m.status === "unmapped"
                                ? "Valeur, ou « Sans objet »"
                                : ""
                          }
                          value={values[key] ?? ""}
                          onChange={(e) =>
                            setValues((v) => ({ ...v, [key]: e.target.value }))
                          }
                        />
                      )}
                    </td>
                    <td className="py-2 pr-3">
                      <Badge tone={status.tone}>{status.label}</Badge>
                    </td>
                    <td className="py-2 text-xs text-slate-600">
                      {m.source ? String(m.source) : "—"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : null}

      {doc.fidelity.length ? (
        <details className="mt-3 text-sm" open={failed.length > 0}>
          <summary className="cursor-pointer">
            Fidélité au modèle :{" "}
            {failed.length
              ? `${failed.length} écart(s)`
              : "aucun écart détecté"}
          </summary>
          <ul className="mt-2 space-y-1">
            {doc.fidelity.map((c) => (
              <li key={c.id}>
                <Badge tone={OUTCOMES[c.outcome].tone}>
                  {OUTCOMES[c.outcome].label}
                </Badge>{" "}
                {c.label}
                {c.detail ? (
                  <span className="text-xs text-slate-500"> · {c.detail}</span>
                ) : null}
              </li>
            ))}
          </ul>
        </details>
      ) : null}

      <div className="mt-4 flex flex-wrap gap-2">
        <button
          type="button"
          className={BTN_PRIMARY}
          disabled={!dirty || busy !== null}
          onClick={() =>
            void onPatch(doc, {
              sections: changedSections.length ? changedSections : null,
              values: Object.keys(changedValues).length ? changedValues : null,
            })
          }
        >
          Enregistrer une nouvelle version
        </button>
        {doc.status === "validated" ? (
          <button
            type="button"
            className={BTN_SECONDARY}
            disabled={busy !== null}
            onClick={() => void onPatch(doc, { status: "draft" })}
          >
            Repasser en brouillon
          </button>
        ) : (
          <button
            type="button"
            className={BTN_SECONDARY}
            disabled={dirty || busy !== null}
            title={dirty ? "Enregistrez d'abord vos corrections" : undefined}
            onClick={() => void onPatch(doc, { status: "validated" })}
          >
            Valider la pièce
          </button>
        )}
      </div>

      {doc.versions.length ? (
        <details className="mt-3 text-sm text-slate-700">
          <summary className="cursor-pointer">
            Historique ({doc.versions.length} version(s))
          </summary>
          <ul className="mt-2 space-y-1">
            {doc.versions.map((v) => (
              <li key={v.version}>
                <a className="underline" href={`${base}?version=${v.version}`}>
                  v{v.version}
                </a>{" "}
                {ORIGINS[v.origin] ?? v.origin} ·{" "}
                {new Date(v.created_at).toLocaleString("fr-FR")}
                {v.note ? (
                  <span className="text-xs text-slate-500"> · {v.note}</span>
                ) : null}
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </Card>
  );
}

/** « 1 234,50 », « 1.234,56 », « 12 000 € » -> nombre ; texte brut si illisible, pour que
 * l'API le refuse (422) au lieu d'effacer le prix en silence. */
function parsePrice(raw: string): number | string {
  let text = raw.replace(/[\s\u00a0\u202f€]/g, "");
  if (text.includes(",")) text = text.replace(/\./g, "").replace(",", ".");
  const value = Number(text);
  return text !== "" && Number.isFinite(value) ? value : raw;
}
