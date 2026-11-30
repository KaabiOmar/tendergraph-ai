import { connection } from "next/server";
import { Suspense } from "react";
import { RecommendationsExplorer } from "@/components/recommendations-explorer";
import { PageHeader, ProblemPanel, Skeleton } from "@/components/ui";
import { settle } from "@/lib/api/client";
import { requireUser, serverApi } from "@/lib/api/server";
import { formatDateTime } from "@/lib/format";

export const metadata = { title: "Opportunités" };

export default function OpportunitiesPage() {
  return (
    <>
      <PageHeader title="Opportunités recommandées">
        Avis BOAMP et TED classés par le dernier matching selon leur pertinence pour le profil de l&apos;entreprise.
      </PageHeader>
      <Suspense fallback={<Skeleton lines={6} label="Chargement des recommandations…" />}>
        <Recommendations />
      </Suspense>
    </>
  );
}

async function Recommendations() {
  await connection();
  await requireUser();
  const api = await serverApi();
  const res = await settle(api.GET("/api/v1/recommendations", { params: { query: { limit: 20 } } }));
  if (!res.ok) return <ProblemPanel problem={res.problem} context="Recommandations indisponibles" />;
  const { items, next_cursor, run } = res.data;
  return (
    <div className="space-y-4">
      {run ? (
        <p className="text-xs text-slate-600">
          Matching du {formatDateTime(run.finished_at ?? run.started_at)} · méthode <span className="font-mono">{run.method}</span> ·{" "}
          {run.candidate_count.toLocaleString("fr-FR")} avis candidats évalués.
        </p>
      ) : (
        <p className="text-sm text-slate-600">Aucun matching n&apos;a encore été exécuté.</p>
      )}
      <RecommendationsExplorer initialItems={items} initialCursor={next_cursor ?? null} />
    </div>
  );
}
