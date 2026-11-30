import type { Schemas } from "@/lib/api/client";
import { formatDecimal } from "@/lib/format";
import { Badge, Card, CardTitle } from "./ui";

type Terms = Schemas["NoticeTerms"];

const KIND: Record<string, string> = {
  price: "Prix",
  quality: "Qualité",
  cost: "Coût",
  other: "Autre",
};
const SELECTION: Record<string, string> = {
  suitability: "Aptitude à exercer",
  economic: "Capacité économique et financière",
  technical: "Capacité technique et professionnelle",
  other: "Conditions",
};

function months(value: number): string {
  if (value >= 12 && Number.isInteger(value / 12)) return `${value / 12} an(s)`;
  return `${formatDecimal(value)} mois`;
}

/** Conditions de participation et critères d'attribution lus dans l'avis. */
export function NoticeTermsCard({
  terms,
}: {
  terms: Terms | null | undefined;
}) {
  if (!terms) return null;
  const criteria = terms.award_criteria ?? [];
  const selection = terms.selection ?? [];
  const documents = terms.documents ?? [];
  const facts: string[] = [];
  if (terms.duration_months != null)
    facts.push(`Durée : ${months(terms.duration_months)}`);
  if (terms.lots != null && terms.lots > 1) facts.push(`${terms.lots} lots`);
  if (terms.variants_allowed != null)
    facts.push(
      terms.variants_allowed ? "Variantes autorisées" : "Variantes interdites",
    );
  if (terms.site_visit)
    facts.push(
      terms.site_visit === "mandatory"
        ? "Visite obligatoire"
        : "Visite possible",
    );

  return (
    <Card>
      <CardTitle>Ce que dit l&apos;avis</CardTitle>
      <div className="space-y-3 text-sm">
        {terms.reserved ? <Badge tone="warning">Marché réservé</Badge> : null}
        <div>
          <p className="font-medium text-slate-900">
            Critères d&apos;attribution
          </p>
          {criteria.length ? (
            <ul className="mt-1 space-y-1">
              {criteria.map((c, i) => (
                <li
                  key={`${c.label}-${i}`}
                  className="flex items-start justify-between gap-2"
                >
                  <span>
                    {c.label}{" "}
                    <span className="text-xs text-slate-500">
                      ({KIND[c.kind] ?? c.kind})
                    </span>
                  </span>
                  {c.weight != null ? (
                    <span className="tabular-nums font-medium">
                      {formatDecimal(c.weight)}
                      {c.unit === "%" ? " %" : " pts"}
                    </span>
                  ) : null}
                </li>
              ))}
              {terms.criteria_vary_by_lot ? (
                <li className="text-xs text-slate-500">
                  Premier lot ; les critères varient selon les lots.
                </li>
              ) : null}
            </ul>
          ) : terms.award_basis ? (
            <p className="mt-1 text-slate-700">« {terms.award_basis} »</p>
          ) : (
            <p className="mt-1 text-slate-600">
              Non précisés dans l&apos;avis.
            </p>
          )}
        </div>
        {documents.length ? (
          <div>
            <p className="font-medium text-slate-900">Pièces citées</p>
            <p className="mt-1 text-slate-700">{documents.join(", ")}</p>
          </div>
        ) : null}
        {selection.length ? (
          <details>
            <summary className="cursor-pointer font-medium text-slate-900">
              Conditions de participation ({selection.length})
            </summary>
            <ul className="mt-1 space-y-2">
              {selection.map((s, i) => (
                <li key={i}>
                  <span className="text-xs text-slate-500">
                    {SELECTION[s.kind] ?? s.kind}
                  </span>
                  <p className="whitespace-pre-line text-slate-700">{s.text}</p>
                </li>
              ))}
            </ul>
          </details>
        ) : null}
        {terms.guarantees ? (
          <p className="text-slate-700">Garanties : {terms.guarantees}</p>
        ) : null}
        {facts.length ? (
          <p className="text-slate-700">{facts.join(" · ")}</p>
        ) : null}
        <p className="text-xs text-slate-500">
          Repris de l&apos;avis officiel ; le règlement de consultation fait
          foi.
        </p>
      </div>
    </Card>
  );
}
