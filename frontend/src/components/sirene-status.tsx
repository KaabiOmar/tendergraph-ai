"use client";

import { useState } from "react";
import { api, settle, type Problem, type Schemas } from "@/lib/api/client";
import { formatDay } from "@/lib/format";
import { BTN_PRIMARY, BTN_SECONDARY } from "./actions";
import { Badge, Card, CardTitle, ExternalLink, ProblemPanel } from "./ui";

type Check = Schemas["SireneCheck"];
type Field = Schemas["SireneDifference"]["field"];

/** Statut administratif et écarts avec SIRENE : proposés, appliqués seulement sur confirmation. */
export function SireneStatus({
  companyId,
  initial,
}: {
  companyId: string;
  initial: Check;
}) {
  const [check, setCheck] = useState(initial);
  const [selected, setSelected] = useState<Field[]>([]);
  const [problem, setProblem] = useState<Problem | null>(null);
  const [busy, setBusy] = useState<"check" | "apply" | null>(null);
  const path = { params: { path: { company_id: companyId } } };

  async function recheck() {
    setBusy("check");
    setProblem(null);
    const res = await settle(
      api.POST("/api/v1/companies/{company_id}/sirene/check", path),
    );
    setBusy(null);
    if (!res.ok) return setProblem(res.problem);
    setCheck(res.data);
    setSelected([]);
  }

  async function apply() {
    if (!check.siren || !selected.length) return;
    setBusy("apply");
    setProblem(null);
    const res = await settle(
      api.POST("/api/v1/companies/{company_id}/sirene/apply", {
        ...path,
        body: { siren: check.siren, fields: selected },
      }),
    );
    if (!res.ok) {
      setBusy(null);
      return setProblem(res.problem);
    }
    const fresh = await settle(
      api.GET("/api/v1/companies/{company_id}/sirene/check", path),
    );
    setBusy(null);
    if (fresh.ok) setCheck(fresh.data);
    else setProblem(fresh.problem);
    setSelected([]);
  }

  return (
    <Card>
      <CardTitle>Données SIRENE</CardTitle>
      {problem ? <ProblemPanel problem={problem} /> : null}
      {!check.siren ? (
        <p className="text-sm text-slate-600">
          Renseignez le SIREN dans « Modifier mon profil » pour comparer votre
          fiche aux données publiques.
        </p>
      ) : (
        <div className="space-y-3 text-sm">
          <p className="flex flex-wrap items-center gap-2">
            <span>SIREN {check.siren}</span>
            {check.active === false ? (
              <Badge tone="danger">Entreprise cessée selon SIRENE</Badge>
            ) : null}
            {check.active === true ? (
              <Badge tone="success">Active selon SIRENE</Badge>
            ) : null}
            <span className="text-xs text-slate-500">
              {check.checked_at
                ? `Contrôlé le ${formatDay(check.checked_at)}`
                : "Jamais contrôlé"}
              {check.source_url ? (
                <>
                  {" · "}
                  <ExternalLink href={check.source_url}>
                    Fiche publique
                  </ExternalLink>
                </>
              ) : null}
            </span>
          </p>
          {check.active === false ? (
            <p
              role="alert"
              className="rounded-md bg-rose-50 p-3 text-rose-950 ring-1 ring-rose-200"
            >
              SIRENE indique que cette entreprise est cessée : une candidature
              déposée en son nom serait irrecevable. Vérifiez le SIREN.
            </p>
          ) : null}
          {check.checked_at && check.differences.length ? (
            <div>
              <p className="mb-2">
                Votre fiche diffère de SIRENE. Cochez ce que vous voulez
                reprendre ; le reste ne change pas.
              </p>
              <ul className="space-y-1">
                {check.differences.map((d) => (
                  <li key={d.field}>
                    <label className="flex items-start gap-2">
                      <input
                        type="checkbox"
                        aria-label={`Reprendre « ${d.label} » de SIRENE`}
                        className="mt-1"
                        checked={selected.includes(d.field)}
                        onChange={(e) =>
                          setSelected((s) =>
                            e.target.checked
                              ? [...s, d.field]
                              : s.filter((f) => f !== d.field),
                          )
                        }
                      />
                      <span>
                        <span className="font-medium">{d.label}</span> :{" "}
                        {d.profile ?? <em>non renseigné</em>} →{" "}
                        <strong>{d.sirene}</strong>
                      </span>
                    </label>
                  </li>
                ))}
              </ul>
              {check.differences.some((d) => d.field === "naf_code") ? (
                <p className="mt-1 text-xs text-slate-500">
                  Le code NAF décrit l&apos;activité déclarée à l&apos;INSEE ;
                  il ne prouve aucune compétence.
                </p>
              ) : null}
            </div>
          ) : check.checked_at ? (
            <p className="text-slate-600">
              Votre fiche correspond aux données SIRENE.
            </p>
          ) : null}
          <div className="flex flex-wrap gap-2">
            {selected.length ? (
              <button
                type="button"
                className={BTN_PRIMARY}
                disabled={busy !== null}
                onClick={() => void apply()}
              >
                {busy === "apply"
                  ? "Application…"
                  : `Reprendre ${selected.length} valeur(s) de SIRENE`}
              </button>
            ) : null}
            <button
              type="button"
              className={BTN_SECONDARY}
              disabled={busy !== null}
              onClick={() => void recheck()}
            >
              {busy === "check" ? "Contrôle…" : "Revérifier dans SIRENE"}
            </button>
          </div>
        </div>
      )}
    </Card>
  );
}
