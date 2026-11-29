import Link from "next/link";
import { connection } from "next/server";
import { Suspense } from "react";
import { GenerationPanel } from "@/components/bid/generation";
import { BidWorkspace } from "@/components/bid/workspace";
import {
  ExternalLink,
  PageHeader,
  ProblemPanel,
  Skeleton,
} from "@/components/ui";
import { settle } from "@/lib/api/client";
import { requireUser, serverApi } from "@/lib/api/server";

export const metadata = { title: "Préparer une candidature" };

export default function ApplicationPage({
  params,
}: PageProps<"/candidatures/[id]">) {
  return (
    <Suspense fallback={<Skeleton lines={6} label="Chargement du dossier…" />}>
      <Loader params={params} />
    </Suspense>
  );
}

async function Loader({ params }: { params: Promise<{ id: string }> }) {
  await connection();
  await requireUser();
  const { id } = await params;
  const api = await serverApi();
  const path = { params: { path: { application_id: id } } };
  const [app, files, reqs, matrix, templates, generated, exports] =
    await Promise.all([
      settle(api.GET("/api/v1/applications/{application_id}", path)),
      settle(api.GET("/api/v1/applications/{application_id}/documents", path)),
      settle(
        api.GET("/api/v1/applications/{application_id}/requirements", path),
      ),
      settle(api.GET("/api/v1/applications/{application_id}/compliance", path)),
      settle(api.GET("/api/v1/applications/{application_id}/templates", path)),
      settle(
        api.GET(
          "/api/v1/applications/{application_id}/generated-documents",
          path,
        ),
      ),
      settle(api.GET("/api/v1/applications/{application_id}/exports", path)),
    ]);
  if (!app.ok)
    return (
      <ProblemPanel problem={app.problem} context="Dossier indisponible" />
    );
  const t = app.data.tender;
  return (
    <>
      <PageHeader title="Préparer une candidature">
        <span className="font-medium text-slate-900">{t.title}</span>
        <span className="block">
          {t.buyer_name ?? "Acheteur non renseigné"} ·{" "}
          {t.official_url ? (
            <ExternalLink href={t.official_url}>Avis officiel</ExternalLink>
          ) : null}{" "}
          ·{" "}
          <Link href="/candidatures" className="underline">
            Tous les dossiers
          </Link>
        </span>
      </PageHeader>
      <p className="mb-4 rounded-md bg-sky-50 p-3 text-sm text-sky-950 ring-1 ring-sky-200">
        L&apos;assistant aide à préparer le dossier ; il ne garantit ni sa
        conformité juridique ni sa recevabilité. Vous restez responsable des
        pièces déposées, et le dépôt se fait par vous sur la plateforme de
        l&apos;acheteur.
      </p>
      <BidWorkspace
        application={app.data}
        initialFiles={files.ok ? files.data : []}
        initialRequirements={reqs.ok ? reqs.data : []}
        initialMatrix={
          matrix.ok ? matrix.data : { rows: [], summary: {}, blocking: 0 }
        }
      />
      <GenerationPanel
        applicationId={app.data.id}
        initialTemplates={
          templates.ok ? templates.data : { pieces: [], library: [] }
        }
        initialDocuments={generated.ok ? generated.data : []}
        initialExports={exports.ok ? exports.data : []}
      />
    </>
  );
}
