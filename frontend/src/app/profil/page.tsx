import Link from "next/link";
import { connection } from "next/server";
import { BTN_PRIMARY } from "@/components/actions";
import { Suspense } from "react";
import { Badge, Card, CardTitle, ExternalLink, Missing, PageHeader, ProblemPanel, Skeleton } from "@/components/ui";
import { settle, type Schemas } from "@/lib/api/client";
import { requireUser, serverApi } from "@/lib/api/server";
import { formatDay } from "@/lib/format";
import { skillKindLabel } from "@/lib/labels";
import { SireneStatus } from "@/components/sirene-status";

export const metadata = { title: "Profil entreprise" };

export default function ProfilePage() {
  return (
    <>
      <PageHeader title="Profil entreprise">Compétences et références utilisées par le moteur de recommandation.</PageHeader>
      <Suspense fallback={<Skeleton lines={5} label="Chargement du profil…" />}>
        <Profile />
      </Suspense>
    </>
  );
}

const KIND_ORDER = ["descriptor", "cpv"];
const KIND_TITLES: Record<string, string> = { descriptor: "Descripteurs BOAMP", cpv: "Codes CPV" };

function SkillTable({ skills }: { skills: Schemas["Skill"][] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-500">
          <tr>
            <th scope="col" className="py-2 pr-3 font-medium">Compétence</th>
            <th scope="col" className="py-2 pr-3 font-medium">Source</th>
            <th scope="col" className="py-2 pr-3 text-right font-medium">Occurrences</th>
            <th scope="col" className="py-2 font-medium">Validation</th>
          </tr>
        </thead>
        <tbody>
          {skills.map((s) => (
            <tr key={`${s.kind}-${s.label}`} className="border-b border-slate-100 last:border-0">
              <td className="py-2 pr-3 font-medium text-slate-900">{s.label}</td>
              <td className="py-2 pr-3 text-slate-700">{s.source}</td>
              <td className="py-2 pr-3 text-right tabular-nums">{s.occurrences}</td>
              <td className="py-2">{s.validated ? <Badge tone="success">Validée</Badge> : <Badge tone="warning">Non validée</Badge>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

async function Profile() {
  await connection();
  await requireUser();
  const api = await serverApi();
  const res = await settle(api.GET("/api/v1/companies/me"));
  if (!res.ok) return <ProblemPanel problem={res.problem} context="Profil indisponible" />;
  const p = res.data;
  const sirene = await settle(api.GET("/api/v1/companies/{company_id}/sirene/check", { params: { path: { company_id: p.id } } }));
  const kinds = [...new Set(p.skills.map((s) => s.kind))].sort(
    (a, b) => (KIND_ORDER.indexOf(a) + 1 || 99) - (KIND_ORDER.indexOf(b) + 1 || 99),
  );

  return (
    <div className="space-y-6">
      <div role="note" className="flex flex-wrap items-start justify-between gap-3 rounded-lg border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950">
        <div>
          <p className="font-semibold">Provenance du profil (version {p.profile_version})</p>
          <p className="mt-1">{p.profile_source}</p>
        </div>
        <Link href="/onboarding" className={BTN_PRIMARY}>
          Modifier mon profil
        </Link>
      </div>

      {sirene.ok ? <SireneStatus companyId={p.id} initial={sirene.data} /> : null}

      <Card>
        <CardTitle>Profil déclaré</CardTitle>
        <dl className="grid gap-3 text-sm sm:grid-cols-3">
          <div>
            <dt className="text-xs text-slate-500">Domaines</dt>
            <dd className="mt-1 flex flex-wrap gap-1">{p.sectors.length ? p.sectors.map((x) => <Badge key={x}>{x}</Badge>) : <Missing />}</dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500">Prestations</dt>
            <dd className="mt-1">{p.services.length ? <ul className="list-disc pl-4">{p.services.map((x) => <li key={x}>{x}</li>)}</ul> : <Missing />}</dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500">Zones d&apos;intervention</dt>
            <dd className="mt-1 flex flex-wrap gap-1">
              {p.nationwide ? <Badge tone="info">Partout en France</Badge> : null}
              {p.intervention_departments.map((d) => <Badge key={d}>{d}</Badge>)}
              {!p.nationwide && !p.intervention_departments.length ? <Missing /> : null}
            </dd>
          </div>
        </dl>
      </Card>

      <Card>
        <CardTitle>{p.name}</CardTitle>
        <dl className="grid gap-3 text-sm sm:grid-cols-3">
          <div>
            <dt className="text-xs text-slate-500">SIREN</dt>
            <dd>{p.siren ?? <Missing />}</dd>
          </div>
          <div className="sm:col-span-2">
            <dt className="text-xs text-slate-500">Description</dt>
            <dd>{p.description ?? <Missing />}</dd>
          </div>
          <div className="sm:col-span-3">
            <dt className="text-xs text-slate-500">Départements d&apos;intervention observés ({p.departments.length})</dt>
            <dd className="mt-1 flex flex-wrap gap-1">
              {p.departments.length ? p.departments.map((d) => <Badge key={d}>{d}</Badge>) : <Missing />}
            </dd>
          </div>
        </dl>
      </Card>

      {kinds.length === 0 ? (
        <Card>
          <CardTitle>Compétences</CardTitle>
          <Missing />
        </Card>
      ) : (
        kinds.map((k) => {
          const group = p.skills.filter((s) => s.kind === k);
          return (
            <Card key={k}>
              <CardTitle>
                {KIND_TITLES[k] ?? skillKindLabel(k)} ({group.length})
              </CardTitle>
              <SkillTable skills={group} />
            </Card>
          );
        })
      )}

      <Card>
        <CardTitle>Références — marchés remportés ({p.references.length})</CardTitle>
        {p.references.length ? (
          <ul className="divide-y divide-slate-100">
            {p.references.map((r) => (
              <li key={r.id} className="py-3 text-sm">
                <p className="font-medium text-slate-900">{r.title}</p>
                <p className="text-slate-600">
                  {r.buyer_name ?? <Missing>Acheteur non renseigné</Missing>} · attribué le {formatDay(r.awarded_on)} · Dép.{" "}
                  {r.departments.length ? r.departments.join(", ") : <Missing />}
                </p>
                {r.source_url ? <ExternalLink href={r.source_url}>Avis d&apos;attribution (BOAMP)</ExternalLink> : <Missing>Lien non renseigné</Missing>}
              </li>
            ))}
          </ul>
        ) : (
          <Missing>Aucune référence</Missing>
        )}
      </Card>
    </div>
  );
}
