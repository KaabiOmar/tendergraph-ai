import { connection } from "next/server";
import { Suspense } from "react";
import { PipelineBoard } from "@/components/pipeline-board";
import { PageHeader, ProblemPanel, Skeleton } from "@/components/ui";
import { settle } from "@/lib/api/client";
import { requireUser, serverApi } from "@/lib/api/server";

export const metadata = { title: "Pipeline" };

export default function PipelinePage() {
  return (
    <>
      <PageHeader title="Pipeline commercial">Opportunités retenues, regroupées par statut. Modifiez le statut ou ajoutez des notes.</PageHeader>
      <Suspense fallback={<Skeleton lines={4} label="Chargement du pipeline…" />}>
        <Pipeline />
      </Suspense>
    </>
  );
}

async function Pipeline() {
  await connection();
  await requireUser();
  const api = await serverApi();
  const res = await settle(api.GET("/api/v1/opportunities", { params: { query: { limit: 100 } } }));
  if (!res.ok) return <ProblemPanel problem={res.problem} context="Pipeline indisponible" />;
  return <PipelineBoard initialItems={res.data.items} initialCursor={res.data.next_cursor ?? null} />;
}
