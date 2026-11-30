import Link from "next/link";
import { connection } from "next/server";
import { Suspense, type ReactNode } from "react";
import { RunMatchingButton } from "@/components/actions";
import { ScoreInline, ScoreNotice } from "@/components/score";
import { Badge, Card, CardTitle, ExternalLink, Missing, PageHeader, ProblemPanel, Skeleton } from "@/components/ui";
import { settle, type RecommendationItem, type Schemas } from "@/lib/api/client";
import { requireUser, serverApi } from "@/lib/api/server";
import { formatDateTime, formatDay, formatEur, formatInt, formatPct } from "@/lib/format";
import { RUN_STATUS_LABELS } from "@/lib/labels";

export const metadata = { title: { absolute: "Vue d'ensemble · TenderGraph AI" } };

export default function DashboardPage() {
  return (
    <>
      <PageHeader title="Vue d'ensemble">Synthèse des appels d&apos;offres collectés et des recommandations du dernier matching.</PageHeader>
      <Suspense fallback={<Skeleton lines={6} label="Chargement du tableau de bord…" />}>
        <Dashboard />
      </Suspense>
    </>
  );
}

function Kpi({ label, value, hint }: { label: string; value: ReactNode; hint?: ReactNode }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
      <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</dt>
      <dd className="mt-1 text-2xl font-semibold tabular-nums text-slate-900">{value}</dd>
      {hint ? <dd className="mt-1 text-xs text-slate-600">{hint}</dd> : null}
    </div>
  );
}

function CompactItem({ item, showDeadline = false }: { item: RecommendationItem; showDeadline?: boolean }) {
  const t = item.tender;
  return (
    <li className="flex flex-col gap-2 border-b border-slate-100 py-3 last:border-0">
      <div className="min-w-0 space-y-0.5">
        <Link href={`/opportunites/${item.id}`} className="font-medium leading-snug text-slate-900 hover:text-indigo-800 hover:underline">
          <span className="mr-1 tabular-nums text-slate-500">#{item.rank}</span>
          {t.title}
        </Link>
        <p className="text-sm text-slate-600">
          {t.buyer_name ?? <Missing>Acheteur non renseigné</Missing>}
          {" · "}Dép. {t.departments.length ? t.departments.join(", ") : <Missing />}
        </p>
        <p className="text-sm text-slate-600">
          {showDeadline ? (
            <>
              Date limite : <strong className="font-semibold text-slate-900">{formatDateTime(t.deadline_at)}</strong>
            </>
          ) : (
            <>Montant estimé : {t.estimated_amount_eur != null ? formatEur(t.estimated_amount_eur) : <Missing />}</>
          )}
        </p>
      </div>
      <div className="shrink-0">
        <ScoreInline score={item.score} />
      </div>
    </li>
  );
}

const BANNER_SKILLS = 3;
const BANNER_BUYERS = 3;

/** Domaine d'activité de l'entreprise suivie : marchés remportés, sinon profil déclaré. */
function ProfileBanner({ profile }: { profile: Schemas["CompanyProfile"] }) {
  const domain = profile.skills
    .filter((s) => s.kind === "descriptor")
    .sort((a, b) => b.occurrences - a.occurrences)
    .slice(0, BANNER_SKILLS);
  const buyers = [...new Set(profile.references.map((r) => r.buyer_name).filter((b): b is string => !!b))].slice(
    0,
    BANNER_BUYERS,
  );
  const hasAwards = domain.length > 0;
  return (
    <section
      aria-label="Entreprise suivie"
      className="rounded-lg border border-indigo-200 bg-indigo-50 p-4 text-sm text-indigo-950"
    >
      <p className="text-xs font-medium uppercase tracking-wide text-indigo-700">Entreprise suivie</p>
      <p className="mt-1 text-lg font-semibold">{profile.name}</p>
      {hasAwards ? (
        <>
          <p className="mt-2">
            Domaine d&apos;activité observé sur ses {profile.references.length} marchés publics remportés :
          </p>
          <div className="mt-1 flex flex-wrap gap-1">
            {domain.map((s) => (
              <Badge key={s.label}>
                {s.label} · {s.occurrences} marchés
              </Badge>
            ))}
          </div>
          {buyers.length ? <p className="mt-2 text-indigo-900">Clients publics, par exemple : {buyers.join(", ")}.</p> : null}
        </>
      ) : (
        <>
          <p className="mt-2">Profil déclaré par l&apos;entreprise :</p>
          <div className="mt-1 flex flex-wrap gap-1">
            {[...profile.sectors, ...profile.services].slice(0, 6).map((x) => (
              <Badge key={x}>{x}</Badge>
            ))}
            {!profile.sectors.length && !profile.services.length ? <Missing>Aucun domaine ni prestation déclarés</Missing> : null}
          </div>
        </>
      )}
      {profile.sectors.length && hasAwards ? (
        <p className="mt-2">Domaines déclarés : {profile.sectors.join(", ")}.</p>
      ) : null}
      <p className="mt-2">
        Les recommandations ci-dessous sont les appels d&apos;offres ouverts les plus proches de ce profil.{" "}
        <Link href="/profil" className="font-medium text-indigo-700 underline">Voir le profil complet</Link>
      </p>
    </section>
  );
}

function FallbackCompany({ name }: { name: string }) {
  return (
    <p className="text-sm text-slate-700">
      Entreprise suivie : <strong>{name}</strong> —{" "}
      <Link href="/profil" className="font-medium text-indigo-700 underline">voir la provenance du profil</Link>
    </p>
  );
}

async function Dashboard() {
  await connection();
  await requireUser();
  const api = await serverApi();
  const [res, profile] = await Promise.all([
    settle(api.GET("/api/v1/dashboard")),
    settle(api.GET("/api/v1/companies/me")),
  ]);
  if (!res.ok) return <ProblemPanel problem={res.problem} context="Tableau de bord indisponible" />;
  const d = res.data;
  const run = d.run;

  return (
    <div className="space-y-6">
      {profile.ok ? <ProfileBanner profile={profile.data} /> : <FallbackCompany name={d.company_name} />}

      <dl className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <Kpi label="Appels d'offres ouverts" value={formatInt(d.open_calls)} />
        <Kpi label="Nouveaux sur 7 jours" value={formatInt(d.new_last_7_days)} />
        <Kpi label="Recommandations" value={formatInt(d.recommendations)} />
        <Kpi label="Prioritaires" value={formatInt(d.priority)} hint={<>Score global ≥ {formatPct(d.priority_threshold)}</>} />
        <Kpi label="Dans le pipeline" value={formatInt(d.saved)} />
        <Kpi
          label="Montant estimé des 10 premières"
          value={d.amounts_top.with_amount > 0 ? formatEur(d.amounts_top.total_eur) : <Missing />}
          hint={
            <>
              Montant estimé déclaré par l&apos;acheteur, sur {d.amounts_top.with_amount} avis ; {d.amounts_top.without_amount} sans montant.
            </>
          }
        />
      </dl>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardTitle>Top 5 des recommandations</CardTitle>
          {d.top.length ? (
            <ol>{d.top.map((i) => <CompactItem key={i.id} item={i} />)}</ol>
          ) : (
            <p className="text-sm text-slate-600">Aucune recommandation pour le moment.</p>
          )}
          <ScoreNotice />
          <p className="mt-3 text-sm">
            <Link href="/opportunites" className="font-medium text-indigo-700 underline">Toutes les opportunités</Link>
          </p>
        </Card>
        <Card>
          <CardTitle>Échéances sous 14 jours</CardTitle>
          {d.upcoming_deadlines.length ? (
            <ol>{d.upcoming_deadlines.map((i) => <CompactItem key={i.id} item={i} showDeadline />)}</ol>
          ) : (
            <p className="text-sm text-slate-600">Aucune recommandation n&apos;arrive à échéance dans les 14 prochains jours.</p>
          )}
        </Card>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardTitle>Fenêtre de données</CardTitle>
          <dl className="grid grid-cols-1 gap-2 text-sm sm:grid-cols-2">
            <div>
              <dt className="text-xs text-slate-500">Période couverte (publication)</dt>
              <dd>
                {formatDay(d.data_window.first_published)} → {formatDay(d.data_window.last_published)}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-slate-500">Dernière collecte</dt>
              <dd>{formatDateTime(d.data_window.last_collected_at)}</dd>
            </div>
            <div>
              <dt className="text-xs text-slate-500">Avis en base</dt>
              <dd className="tabular-nums">{formatInt(d.data_window.tenders)}</dd>
            </div>
            <div>
              <dt className="text-xs text-slate-500">Source</dt>
              <dd>
                <ExternalLink href="https://www.boamp.fr/">BOAMP</ExternalLink> ·{" "}
                <ExternalLink href="https://ted.europa.eu/">TED</ExternalLink>
              </dd>
            </div>
          </dl>
        </Card>
        <Card>
          <CardTitle>Dernier matching</CardTitle>
          {run ? (
            <dl className="grid grid-cols-1 gap-2 text-sm sm:grid-cols-2">
              <div className="sm:col-span-2">
                <dt className="text-xs text-slate-500">Méthode</dt>
                <dd className="break-words font-mono text-xs">{run.method}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Modèle</dt>
                <dd className="break-words font-mono text-xs">{run.model_id}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Statut</dt>
                <dd>{RUN_STATUS_LABELS[run.status] ?? run.status}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Date</dt>
                <dd>{formatDateTime(run.finished_at ?? run.started_at)}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Avis candidats évalués</dt>
                <dd className="tabular-nums">{formatInt(run.candidate_count)}</dd>
              </div>
            </dl>
          ) : (
            <p className="text-sm text-slate-600">Aucun matching n&apos;a encore été exécuté.</p>
          )}
          <div className="mt-4">
            <RunMatchingButton />
          </div>
        </Card>
      </div>
    </div>
  );
}
