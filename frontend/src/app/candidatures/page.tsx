import Link from "next/link";
import { connection } from "next/server";
import { Suspense } from "react";
import { Badge, Card, PageHeader, ProblemPanel, Skeleton } from "@/components/ui";
import { settle } from "@/lib/api/client";
import { requireUser, serverApi } from "@/lib/api/server";
import { formatDateTime } from "@/lib/format";

export const metadata = { title: "Candidatures" };

export default function ApplicationsPage() {
  return (
    <>
      <PageHeader title="Candidatures">Dossiers en préparation, un par appel d&apos;offres.</PageHeader>
      <Suspense fallback={<Skeleton lines={4} label="Chargement des dossiers…" />}>
        <List />
      </Suspense>
    </>
  );
}

async function List() {
  await connection();
  await requireUser();
  const api = await serverApi();
  const res = await settle(api.GET("/api/v1/applications"));
  if (!res.ok) return <ProblemPanel problem={res.problem} context="Dossiers indisponibles" />;
  if (!res.data.items.length) {
    return (
      <p className="rounded-lg border border-dashed border-slate-300 bg-white p-6 text-center text-sm text-slate-600">
        Aucun dossier. Ouvrez une opportunité puis « Préparer une candidature ».
      </p>
    );
  }
  return (
    <ul className="space-y-3">
      {res.data.items.map((a) => (
        <li key={a.id}>
          <Card>
            <Link href={`/candidatures/${a.id}`} className="font-semibold text-slate-900 hover:underline">
              {a.tender.title}
            </Link>
            <p className="mt-1 flex flex-wrap items-center gap-2 text-sm text-slate-600">
              <Badge tone="info">{a.status}</Badge>
              {a.files} document(s) · {a.requirements} exigence(s), {a.validated} validée(s) · mis à jour le {formatDateTime(a.updated_at)}
            </p>
          </Card>
        </li>
      ))}
    </ul>
  );
}
