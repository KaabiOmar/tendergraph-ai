import Link from "next/link";
import { connection } from "next/server";
import { Suspense } from "react";
import { Card, PageHeader, ProblemPanel, Skeleton } from "@/components/ui";
import { settle } from "@/lib/api/client";
import { requireUser, serverApi } from "@/lib/api/server";
import { formatDateTime } from "@/lib/format";

export const metadata = { title: "Annotation" };

export default function AnnotationPage() {
  return (
    <>
      <PageHeader title="Annotation">
        Jugez la pertinence d&apos;avis pour des entreprises réelles anonymisées
        : ces notes mesurent la qualité du classement.
      </PageHeader>
      <Suspense
        fallback={<Skeleton lines={3} label="Chargement des campagnes…" />}
      >
        <List />
      </Suspense>
    </>
  );
}

async function List() {
  await connection();
  await requireUser({ allowIncompleteProfile: true }); // annoter ne demande pas de profil
  const api = await serverApi();
  const res = await settle(api.GET("/api/v1/annotation/campaigns"));
  if (!res.ok)
    return (
      <ProblemPanel problem={res.problem} context="Campagnes indisponibles" />
    );
  if (!res.data.length) {
    return (
      <p className="rounded-lg border border-dashed border-slate-300 bg-white p-6 text-center text-sm text-slate-600">
        Aucune campagne pour votre organisation. Elle se crée par la commande
        décrite dans <code>docs/technical/evaluation.md</code>.
      </p>
    );
  }
  return (
    <ul className="space-y-3">
      {res.data.map((c) => (
        <li key={c.id}>
          <Card>
            <p className="font-semibold text-slate-900">{c.name}</p>
            <p className="mt-1 text-sm text-slate-600">
              Vos notes : {c.my_judgments} / {c.items} · {c.judgments} note(s)
              au total, {c.annotators} annotateur(s) · créée le{" "}
              {formatDateTime(c.created_at)}
            </p>
            <div className="mt-3 flex flex-wrap gap-3 text-sm">
              <Link
                className="font-medium underline"
                href={`/annotation/${c.id}`}
              >
                {c.my_judgments >= c.items
                  ? "Revoir mes notes"
                  : c.my_judgments
                    ? "Reprendre"
                    : "Commencer"}
              </Link>
              {c.can_view_report ? (
                <Link
                  className="underline"
                  href={`/annotation/${c.id}/rapport`}
                >
                  Résultats
                </Link>
              ) : null}
            </div>
          </Card>
        </li>
      ))}
    </ul>
  );
}
