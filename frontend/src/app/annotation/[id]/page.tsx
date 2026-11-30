import Link from "next/link";
import { connection } from "next/server";
import { Suspense } from "react";
import { Annotator } from "@/components/annotation/annotator";
import { PageHeader, ProblemPanel, Skeleton } from "@/components/ui";
import { settle } from "@/lib/api/client";
import { requireUser, serverApi } from "@/lib/api/server";

export const metadata = { title: "Annoter" };

export default function AnnotatePage({
  params,
}: PageProps<"/annotation/[id]">) {
  return (
    <>
      <PageHeader title="Annoter">
        <Link href="/annotation" className="underline">
          Toutes les campagnes
        </Link>
      </PageHeader>
      <Suspense fallback={<Skeleton lines={6} label="Chargement de l'avis…" />}>
        <Loader params={params} />
      </Suspense>
    </>
  );
}

async function Loader({ params }: { params: Promise<{ id: string }> }) {
  await connection();
  await requireUser({ allowIncompleteProfile: true }); // annoter ne demande pas de profil
  const { id } = await params;
  const api = await serverApi();
  const res = await settle(
    api.GET("/api/v1/annotation/campaigns/{campaign_id}/task", {
      params: { path: { campaign_id: id } },
    }),
  );
  if (!res.ok)
    return (
      <ProblemPanel problem={res.problem} context="Campagne indisponible" />
    );
  return <Annotator initial={res.data} />;
}
