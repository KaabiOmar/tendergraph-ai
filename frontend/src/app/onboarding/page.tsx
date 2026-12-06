import { connection } from "next/server";
import { Suspense } from "react";
import { Wizard } from "@/components/onboarding/wizard";
import { PageHeader, ProblemPanel, Skeleton } from "@/components/ui";
import { settle } from "@/lib/api/client";
import { requireUser, serverApi } from "@/lib/api/server";

export const metadata = { title: "Profil de l'entreprise" };

export default function OnboardingPage({ searchParams }: { searchParams: Promise<{ etape?: string }> }) {
  return (
    <>
      <PageHeader title="Profil de l'entreprise">
        Ces informations servent à vous recommander des appels d&apos;offres. Tout est enregistré au fur et à mesure : vous pouvez
        reprendre plus tard.
      </PageHeader>
      <Suspense fallback={<Skeleton lines={6} label="Chargement du profil…" />}>
        <OnboardingLoader searchParams={searchParams} />
      </Suspense>
    </>
  );
}

async function OnboardingLoader({ searchParams }: { searchParams: Promise<{ etape?: string }> }) {
  await connection();
  const { etape } = await searchParams;
  const me = await requireUser({ allowIncompleteProfile: true });
  if (!me.company_id) return <ProblemPanel problem={{ title: "Aucune entreprise pour ce compte", status: 404 }} />;
  const api = await serverApi();
  const [state, descriptors] = await Promise.all([
    settle(api.GET("/api/v1/companies/{company_id}/onboarding", { params: { path: { company_id: me.company_id } } })),
    settle(api.GET("/api/v1/taxonomy/descriptors")),
  ]);
  if (!state.ok) return <ProblemPanel problem={state.problem} context="Profil indisponible" />;
  return <Wizard initial={state.data} descriptors={descriptors.ok ? descriptors.data : []} startStep={etape} />;
}
