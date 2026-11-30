import { notFound } from "next/navigation";
import { connection } from "next/server";
import { Suspense } from "react";
import { SaveButton } from "@/components/actions";
import { StartApplicationButton } from "@/components/bid/start-button";
import { FeedbackPanel } from "@/components/feedback";
import { HighlightedText, type HighlightRange } from "@/components/highlighted-text";
import { NoticeTermsCard } from "@/components/notice-terms";
import { ScoreBreakdown } from "@/components/score";
import { Badge, Card, CardTitle, ExternalLink, Missing, ProblemPanel, Skeleton } from "@/components/ui";
import { settle, type RecommendationDetail } from "@/lib/api/client";
import { requireUser, serverApi } from "@/lib/api/server";
import { A_VERIFIER, formatDateTime, formatDay, formatDecimal, formatEur, formatInt } from "@/lib/format";
import { skillKindLabel, sourceLabel } from "@/lib/labels";

const FEATURE_LABELS: Record<string, string> = {
  bm25_log: "Mots en commun avec vos références et prestations",
  dense_centroid: "Proximité de sens avec l'ensemble de votre profil",
  dense_max: "Proximité de sens avec votre référence la plus proche",
  cpv_group: "Mêmes codes CPV que vos marchés remportés",
  cpv_division: "Même famille CPV que vos marchés remportés",
  cpv_missing: "Avis sans code CPV",
  descriptor_share: "Mêmes descripteurs BOAMP que votre profil",
  descriptor_missing: "Avis sans descripteur",
  geography: "Proximité géographique",
  geography_missing: "Lieu non comparable",
  amount_gap: "Écart de montant avec vos marchés habituels",
  amount_missing: "Montant non renseigné",
  contract_type_match: "Type de marché habituel",
  contract_type_missing: "Type de marché non comparable",
  text_missing: "Avis sans description",
  anchors_log: "Richesse de votre profil",
};

const ANCHOR_LABELS: Record<string, string> = {
  reference: "Rapproché d'un marché remporté (avis d'attribution BOAMP)",
  declared_reference: "Rapproché d'une référence déclarée (non vérifiée)",
  service: "Rapproché d'une prestation déclarée",
  declared_profile: "Rapproché des domaines et compétences déclarés",
};

export const metadata = { title: "Analyse d'opportunité" };

export default function RecommendationPage({ params }: { params: Promise<{ id: string }> }) {
  return (
    <Suspense fallback={<Skeleton lines={6} label="Chargement de l'analyse…" />}>
      <RecommendationAnalysis params={params} />
    </Suspense>
  );
}

type Located = { title: HighlightRange[]; description: HighlightRange[]; unlocatedTerms: number };

/**
 * Localise passages et termes dans le texte réel de l'avis.
 * - passages : `char_start`/`char_end` portent sur le champ `field` (`title` ou `description`) ;
 * - termes communs : positions dans le texte `${title}\n${description}` analysé par le moteur
 *   (cf. ai/matching/engine.py). Chaque plage est vérifiée (le texte découpé doit être identique)
 *   avant d'être surlignée : rien n'est surligné « au jugé ».
 */
function locate(rec: RecommendationDetail): Located {
  const title = rec.tender.title;
  const description = rec.tender.description ?? "";
  const out: Located = { title: [], description: [], unlocatedTerms: 0 };

  rec.explanation.passages.forEach((p, i) => {
    const source = p.field === "title" ? title : description;
    if (source.slice(p.char_start, p.char_end) === p.text) {
      out[p.field].push({ start: p.char_start, end: p.char_end, kind: "passage", label: `Passage cité n° ${i + 1}` });
    }
  });

  const offset = title.length + 1;
  for (const t of rec.explanation.common_terms) {
    if (t.char_end <= title.length && title.slice(t.char_start, t.char_end) === t.term) {
      out.title.push({ start: t.char_start, end: t.char_end, kind: "term", label: `Terme commun : ${t.term}` });
    } else if (t.char_start >= offset && description.slice(t.char_start - offset, t.char_end - offset) === t.term) {
      out.description.push({ start: t.char_start - offset, end: t.char_end - offset, kind: "term", label: `Terme commun : ${t.term}` });
    } else {
      out.unlocatedTerms += 1;
    }
  }
  return out;
}

async function RecommendationAnalysis({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  await connection();
  await requireUser();
  const api = await serverApi();
  const res = await settle(api.GET("/api/v1/recommendations/{rec_id}", { params: { path: { rec_id: id } } }));
  if (!res.ok) {
    if (res.problem.status === 404 || res.problem.status === 422) notFound();
    return <ProblemPanel problem={res.problem} context="Analyse indisponible" />;
  }
  const rec = res.data;
  const t = rec.tender;
  const ex = rec.explanation;
  const located = locate(rec);

  return (
    <article className="space-y-6">
      <header className="space-y-3">
        <p className="text-sm text-slate-600">
          Recommandation <span className="font-semibold tabular-nums">#{rec.rank}</span>
          {t.notice_type_label ? <> · {t.notice_type_label}</> : null} · {t.tender_uid}
          {t.version_count > 1 ? <> · {t.version_count} versions de l&apos;avis</> : null}
        </p>
        <h1 className="text-2xl font-semibold leading-snug tracking-tight text-slate-900">
          <HighlightedText text={t.title} ranges={located.title} />
        </h1>
        <p className="text-base text-slate-700">{t.buyer_name ?? <Missing>Acheteur non renseigné</Missing>}</p>
        <dl className="grid grid-cols-2 gap-x-6 gap-y-2 rounded-lg border border-slate-200 bg-white p-4 text-sm shadow-sm md:grid-cols-4">
          <div>
            <dt className="text-xs text-slate-500">Publié le</dt>
            <dd>{formatDay(t.published_on)}</dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500">Date limite de réponse</dt>
            <dd className="font-semibold">{t.deadline_at ? formatDateTime(t.deadline_at) : <Missing />}</dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500">Montant estimé (déclaré par l&apos;acheteur)</dt>
            <dd>{t.estimated_amount_eur != null ? formatEur(t.estimated_amount_eur) : <Missing />}</dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500">Procédure</dt>
            <dd>{t.procedure ?? <Missing />}</dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500">Département(s)</dt>
            <dd>{t.departments.length ? t.departments.join(", ") : <Missing />}</dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500">Type de marché</dt>
            <dd>{t.contract_types.length ? t.contract_types.join(", ") : <Missing />}</dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500">Descripteurs BOAMP</dt>
            <dd>{t.descriptors.length ? t.descriptors.join(", ") : <Missing />}</dd>
          </div>
          <div>
            <dt className="text-xs text-slate-500">Codes CPV</dt>
            <dd>{t.cpv_codes.length ? t.cpv_codes.join(", ") : <Missing />}</dd>
          </div>
        </dl>
        <div className="flex flex-wrap items-start gap-4">
          {t.official_url ? (
            <ExternalLink href={t.official_url}>Voir l&apos;avis officiel ({sourceLabel(t.source)})</ExternalLink>
          ) : (
            <Missing>Lien vers l&apos;avis officiel non renseigné</Missing>
          )}
        </div>
      </header>

      <div className="grid gap-6 lg:grid-cols-[1fr_22rem]">
        <div className="min-w-0 space-y-6">
          <Card>
            <CardTitle>Pourquoi cette opportunité</CardTitle>
            {ex.passages.length === 0 ? (
              <p className="text-sm text-slate-700">
                Aucun passage de l&apos;avis ne justifie ce rapprochement : la recommandation repose uniquement sur les autres signaux
                (termes, compétences, géographie, calendrier) décrits ci-dessous.
              </p>
            ) : (
              <ol className="space-y-4">
                {ex.passages.map((p, i) => (
                  <li key={`${p.field}-${p.char_start}`} className="space-y-2">
                    <p className="text-xs font-medium text-slate-500">
                      Passage cité n° {i + 1} — extrait {p.field === "title" ? "du titre" : "de la description"} de l&apos;avis
                      (caractères {p.char_start}–{p.char_end}) · similarité sémantique {formatDecimal(p.similarity)}
                    </p>
                    <blockquote className="whitespace-pre-line border-l-4 border-amber-400 bg-amber-50 px-3 py-2 text-sm text-slate-900">
                      {p.text}
                    </blockquote>
                    <div className="rounded-md bg-slate-50 p-3 text-sm">
                      <p className="text-xs font-medium uppercase tracking-wide text-slate-500">{ANCHOR_LABELS[p.reference.kind ?? "reference"]}</p>
                      <p className="font-medium text-slate-900">{p.reference.title}</p>
                      {(p.reference.kind ?? "reference") === "reference" || p.reference.kind === "declared_reference" ? (
                        <p className="text-slate-600">
                          {p.reference.buyer_name ?? <Missing>Acheteur non renseigné</Missing>} · attribué le {formatDay(p.reference.awarded_on)}
                        </p>
                      ) : null}
                      {p.reference.source_url ? (
                        <ExternalLink href={p.reference.source_url}>Avis d&apos;attribution (BOAMP)</ExternalLink>
                      ) : null}
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </Card>

          <Card>
            <CardTitle>Description de l&apos;avis</CardTitle>
            <p className="mb-3 flex flex-wrap gap-3 text-xs text-slate-600" aria-label="Légende">
              <span><mark className="bg-amber-100 px-1 text-slate-900">Surligné</mark> passage cité</span>
              <span><span className="font-semibold underline decoration-sky-600 decoration-2 underline-offset-2">Souligné</span> terme commun avec les références</span>
            </p>
            {t.description ? (
              <p className="whitespace-pre-line text-sm leading-relaxed text-slate-800">
                <HighlightedText text={t.description} ranges={located.description} />
              </p>
            ) : (
              <Missing />
            )}
            {located.unlocatedTerms > 0 ? (
              <p className="mt-2 text-xs text-slate-500">
                {located.unlocatedTerms} terme(s) commun(s) n&apos;ont pas pu être localisés dans le texte et ne sont pas surlignés.
              </p>
            ) : null}
          </Card>
        </div>

        <aside className="space-y-6">
          <Card>
            <CardTitle>Score de pertinence</CardTitle>
            <ScoreBreakdown score={rec.score} />
            {rec.user_judgment || rec.user_desired_score != null ? (
              <p className="mt-2 rounded bg-amber-50 p-2 text-xs text-amber-950 ring-1 ring-amber-200">
                Votre jugement :{" "}
                {rec.user_judgment === "not_relevant"
                  ? "écarté (placé après les autres recommandations)"
                  : rec.user_judgment === "relevant"
                    ? "pertinent"
                    : "aucun avis"}
                {rec.user_desired_score != null ? ` · votre note ${rec.user_desired_score}/100` : ""}. Le score ci-dessus reste celui du
                modèle.
              </p>
            ) : null}
            {rec.personalized_version != null && rec.initial_overall != null ? (
              <p className="mt-2 text-xs text-slate-600">
                Recalculé par votre modèle personnalisé (v{rec.personalized_version}) : score initial{" "}
                {Math.round(rec.initial_overall * 100)} %, rang initial {rec.initial_rank}.
              </p>
            ) : null}
          </Card>

          <Card>
            <CardTitle>Actions</CardTitle>
            <div className="space-y-4">
              <StartApplicationButton tenderId={t.id} />
              <SaveButton tenderId={t.id} initiallySaved={rec.saved} />
              <div>
                <p className="mb-2 text-sm text-slate-700">Cette recommandation est-elle pertinente ?</p>
                <FeedbackPanel recommendationId={rec.id} currentScore={rec.score.overall} />
              </div>
            </div>
          </Card>

          <NoticeTermsCard terms={t.terms} />

          <Card>
            <CardTitle>Points à vérifier</CardTitle>
            {ex.to_verify.length ? (
              <ul className="space-y-2 text-sm">
                {ex.to_verify.map((v) => (
                  <li key={v.topic}>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium text-slate-900">{v.topic}</span>
                      <Badge tone={v.status === A_VERIFIER ? "warning" : v.status === "Extrait de l'avis" ? "info" : "neutral"}>{v.status}</Badge>
                    </div>
                    {v.detail ? <p className="text-slate-600">{v.detail}</p> : null}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-slate-600">Aucun point signalé par le moteur — consultez tout de même le règlement de consultation.</p>
            )}
          </Card>

          <Card>
            <CardTitle>Compétences partagées</CardTitle>
            {ex.shared_skills.length ? (
              <ul className="space-y-2 text-sm">
                {ex.shared_skills.map((s) => (
                  <li key={`${s.kind}-${s.label}`}>
                    <span className="font-medium text-slate-900">{s.label}</span> <Badge>{skillKindLabel(s.kind)}</Badge>
                    <p className="text-xs text-slate-600">Source : {s.source}</p>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-slate-600">Aucune compétence du profil ne correspond exactement aux descripteurs ou codes CPV de l&apos;avis.</p>
            )}
          </Card>

          <Card>
            <CardTitle>Termes communs</CardTitle>
            {ex.common_terms.length ? (
              <ul className="flex flex-wrap gap-1.5" aria-label="Termes de l'avis présents dans les références, par rareté décroissante">
                {ex.common_terms.map((c) => (
                  <li key={`${c.term}-${c.char_start}`}>
                    <span className="inline-flex items-center gap-1 rounded bg-sky-50 px-1.5 py-0.5 text-xs text-sky-900 ring-1 ring-inset ring-sky-200" title={`Rareté (idf) : ${formatDecimal(c.weight)}`}>
                      {c.term}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-slate-600">Aucun terme commun avec les références.</p>
            )}
          </Card>

          {ex.model ? (
            <Card>
              <CardTitle>Indice de pertinence du modèle</CardTitle>
              <p className="text-3xl font-semibold tabular-nums text-slate-900">
                {formatDecimal(ex.model.relevance)}
                <span className="text-base font-normal text-slate-500"> / 100</span>
              </p>
              <p className="mt-1 text-xs text-slate-600">
                Modèle entraîné sur des marchés publics réellement remportés (avis d&apos;attribution BOAMP). Ni une probabilité de
                gagner, ni une garantie d&apos;éligibilité.
              </p>
              <p className="mt-3 text-xs font-medium uppercase tracking-wide text-slate-500">Ce qui pèse le plus dans ce score</p>
              <ul className="mt-1 space-y-1 text-sm">
                {ex.model.contributions.map((c) => (
                  <li key={c.feature} className="flex items-center justify-between gap-2">
                    <span>{FEATURE_LABELS[c.feature] ?? c.feature}</span>
                    <span className={`tabular-nums font-medium ${c.contribution >= 0 ? "text-emerald-700" : "text-rose-700"}`}>
                      {c.kind === "linear" ? (c.contribution >= 0 ? "+" : "") : ""}
                      {formatDecimal(c.contribution)}
                    </span>
                  </li>
                ))}
              </ul>
              <p className="mt-2 font-mono text-[11px] text-slate-500">{ex.model.version}</p>
            </Card>
          ) : null}

          <details className="rounded-lg border border-slate-200 bg-white p-4 text-sm shadow-sm">
            <summary className="cursor-pointer font-semibold text-slate-900">Détails techniques du matching</summary>
            <dl className="mt-3 space-y-1.5">
              <div>
                <dt className="text-xs text-slate-500">Méthode</dt>
                <dd className="break-words font-mono text-xs">{ex.method}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Signal lexical (BM25, brut)</dt>
                <dd className="tabular-nums">{formatDecimal(ex.signals.bm25)}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Similarité sémantique (cosinus)</dt>
                <dd className="tabular-nums">{formatDecimal(ex.signals.dense_cosine)}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Proximité sectorielle CPV</dt>
                <dd className="tabular-nums">{formatDecimal(ex.signals.cpv_sector)}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Passages cités</dt>
                <dd className="tabular-nums">{formatInt(rec.passage_count)}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Administratif</dt>
                <dd>{rec.score.administrative == null ? A_VERIFIER : formatDecimal(rec.score.administrative)}</dd>
              </div>
            </dl>
          </details>
        </aside>
      </div>
    </article>
  );
}
