import Link from "next/link";
import { connection } from "next/server";
import { Suspense } from "react";
import {
  Card,
  CardTitle,
  PageHeader,
  ProblemPanel,
  Skeleton,
} from "@/components/ui";
import { settle } from "@/lib/api/client";
import { requireUser, serverApi } from "@/lib/api/server";

export const metadata = { title: "Résultats de l'annotation" };

export default function ReportPage({
  params,
}: PageProps<"/annotation/[id]/rapport">) {
  return (
    <>
      <PageHeader title="Résultats de l'annotation">
        <Link href="/annotation" className="underline">
          Toutes les campagnes
        </Link>
      </PageHeader>
      <Suspense fallback={<Skeleton lines={5} label="Calcul des résultats…" />}>
        <Report params={params} />
      </Suspense>
    </>
  );
}

async function Report({ params }: { params: Promise<{ id: string }> }) {
  await connection();
  await requireUser({ allowIncompleteProfile: true }); // annoter ne demande pas de profil
  const { id } = await params;
  const api = await serverApi();
  const res = await settle(
    api.GET("/api/v1/annotation/campaigns/{campaign_id}/report", {
      params: { path: { campaign_id: id } },
    }),
  );
  if (!res.ok)
    return (
      <ProblemPanel problem={res.problem} context="Résultats indisponibles" />
    );
  const r = res.data;
  const a = r.agreement;
  return (
    <div className="space-y-6">
      <Card>
        <CardTitle>Classement jugé par des personnes</CardTitle>
        <p className="mb-3 text-sm text-slate-600">
          {r.judged_items} avis jugés sur {r.items} · {r.annotators}{" "}
          annotateur(s). Pertinent = note ≥ 2 ; note d&apos;un avis = moyenne
          des annotateurs ; les avis non jugés sont ignorés.
        </p>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
              <tr>
                <th className="py-2 pr-3">Méthode</th>
                <th className="py-2 pr-3 text-right">Entreprises</th>
                <th className="py-2 pr-3 text-right">P@5</th>
                <th className="py-2 pr-3 text-right">P@10</th>
                <th className="py-2 pr-3 text-right">MRR</th>
                <th className="py-2 text-right">nDCG@10</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(r.methods).map(([key, m]) => (
                <tr key={key} className="border-b border-slate-100">
                  <td className="py-2 pr-3">{m.label}</td>
                  <td className="py-2 pr-3 text-right tabular-nums">
                    {m.companies}
                  </td>
                  <td className="py-2 pr-3 text-right tabular-nums">
                    {m.companies ? m["P@5"] : "—"}
                  </td>
                  <td className="py-2 pr-3 text-right tabular-nums">
                    {m.companies ? m["P@10"] : "—"}
                  </td>
                  <td className="py-2 pr-3 text-right tabular-nums">
                    {m.companies ? m.MRR : "—"}
                  </td>
                  <td className="py-2 text-right tabular-nums">
                    {m.companies ? m["nDCG@10"] : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
      <Card>
        <CardTitle>Accord entre annotateurs</CardTitle>
        {a ? (
          <p className="text-sm text-slate-700">
            {a.items} avis jugés par deux personnes : accord exact{" "}
            {a.exact ?? "—"}, à un point près {a.within_one ?? "—"}, sur «
            pertinent » {a.relevant_agreement ?? "—"}, kappa pondéré{" "}
            {a.weighted_kappa ?? "—"}.
          </p>
        ) : (
          <p className="text-sm text-slate-600">
            Il faut au moins deux annotateurs sur les mêmes avis.
          </p>
        )}
        <p className="mt-2 text-xs text-slate-500">
          Contrôle : {r.won_judged} avis réellement remportés par
          l&apos;entreprise ont été jugés, dont {r.won_judged_relevant} jugés
          pertinents (sans que les annotateurs le sachent).
        </p>
      </Card>
      {r.llm ? (
        <Card>
          <CardTitle>LLM juge (à part des notes humaines)</CardTitle>
          <p className="mb-3 text-sm text-slate-600">
            {r.llm.model} ({r.llm.rubric_version}) a noté {r.llm.judged_items}{" "}
            avis à l&apos;aveugle, avec la même grille.{" "}
            <strong>Ce ne sont pas des jugements humains.</strong>
          </p>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                <tr>
                  <th className="py-2 pr-3">Méthode</th>
                  <th className="py-2 pr-3 text-right">P@5</th>
                  <th className="py-2 pr-3 text-right">P@10</th>
                  <th className="py-2 pr-3 text-right">MRR</th>
                  <th className="py-2 text-right">nDCG@10</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(r.llm.methods).map(([key, m]) => (
                  <tr key={key} className="border-b border-slate-100">
                    <td className="py-2 pr-3">{m.label}</td>
                    <td className="py-2 pr-3 text-right tabular-nums">
                      {m["P@5"]}
                    </td>
                    <td className="py-2 pr-3 text-right tabular-nums">
                      {m["P@10"]}
                    </td>
                    <td className="py-2 pr-3 text-right tabular-nums">
                      {m.MRR}
                    </td>
                    <td className="py-2 text-right tabular-nums">
                      {m["nDCG@10"]}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-xs text-slate-500">
            Accord avec les humains :{" "}
            {r.llm.agreement_with_humans
              ? `${r.llm.agreement_with_humans.items} avis, kappa pondéré ${r.llm.agreement_with_humans.weighted_kappa ?? "—"}`
              : "aucun avis noté par les deux"}
            .
          </p>
        </Card>
      ) : null}
    </div>
  );
}
