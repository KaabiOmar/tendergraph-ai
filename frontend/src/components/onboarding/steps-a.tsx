"use client";

import { useState } from "react";
import { api, settle, type OnboardingState, type Problem, type SireneSuggestion } from "@/lib/api/client";
import { BTN_PRIMARY, BTN_SECONDARY } from "../actions";
import { Field, INPUT, TagInput, TriState, textOrNull } from "../forms";
import { Badge, ProblemPanel } from "../ui";
import { ProvenanceBadge, SectionCard, useAutosave, useWizard } from "./wizard";

const SIZE_BANDS = [
  ["micro", "Micro-entreprise (< 10 salariés)"],
  ["pme", "PME"],
  ["eti", "ETI"],
  ["ge", "Grande entreprise"],
] as const;
const LANGUAGES = [
  ["fr", "Français"],
  ["en", "Anglais"],
  ["de", "Allemand"],
  ["es", "Espagnol"],
  ["it", "Italien"],
] as const;
const CONTRACT_TYPES = [
  ["SERVICES", "Services"],
  ["FOURNITURES", "Fournitures"],
  ["TRAVAUX", "Travaux"],
] as const;
const DEPARTMENT_RE = /^(0[1-9]|[1-8]\d|9[0-5]|2A|2B|97[1-6])$/;

export function normalizeDepartment(raw: string): string {
  const v = raw.trim().toUpperCase();
  return v.length === 1 && /\d/.test(v) ? `0${v}` : v;
}

// --- 1. Identité ------------------------------------------------------------------------

type Identity = OnboardingState["identity"];

export function IdentityStep() {
  const { state } = useWizard();
  const [d, setD] = useState<Identity>(state.identity);
  const set = <K extends keyof Identity>(k: K, v: Identity[K]) => setD((x) => ({ ...x, [k]: v }));
  const sirenOk = !d.siren || /^\d{9}$/.test(d.siren);
  const siretOk = !d.siret || (/^\d{14}$/.test(d.siret) && (!d.siren || d.siret.startsWith(d.siren)));
  const websiteOk = !d.website || /^https?:\/\/\S+$/.test(d.website);
  const valid = d.name.trim().length > 0 && sirenOk && siretOk && websiteOk;
  useAutosave(d, (x) => ({ step: "identity", data: x }), valid);

  return (
    <>
      <SireneLookup siren={d.siren ?? ""} onSiren={(v) => set("siren", v || null)} />
      <SectionCard title="Identité de l'entreprise">
        <Field label="Raison sociale" required htmlFor="name" badge={<ProvenanceBadge field="name" />}>
          <input id="name" className={INPUT} value={d.name} onChange={(e) => set("name", e.target.value)} aria-invalid={!d.name.trim()} />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="SIRET du siège" htmlFor="siret" badge={<ProvenanceBadge field="siret" />} hint={siretOk ? undefined : "14 chiffres, commençant par le SIREN."}>
            <input id="siret" inputMode="numeric" className={INPUT} value={d.siret ?? ""} onChange={(e) => set("siret", textOrNull(e.target.value))} aria-invalid={!siretOk} />
          </Field>
          <Field label="Taille" htmlFor="size" badge={<ProvenanceBadge field="size_band" />}>
            <select id="size" className={INPUT} value={d.size_band ?? ""} onChange={(e) => set("size_band", (e.target.value || null) as Identity["size_band"])}>
              <option value="">Non renseigné</option>
              {SIZE_BANDS.map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Site web" htmlFor="website" hint={websiteOk ? undefined : "Adresse complète, commençant par https://"}>
            <input id="website" type="url" className={INPUT} value={d.website ?? ""} onChange={(e) => set("website", textOrNull(e.target.value))} aria-invalid={!websiteOk} />
          </Field>
          <Field
            label="Code NAF"
            htmlFor="naf"
            badge={<ProvenanceBadge field="naf_code" />}
            hint="Activité déclarée à l'INSEE : elle ne sert pas à déduire vos compétences."
          >
            <input id="naf" className={INPUT} value={d.naf_code ?? ""} onChange={(e) => set("naf_code", textOrNull(e.target.value))} />
          </Field>
        </div>
        <Field label="Présentation" htmlFor="description" hint="Quelques phrases sur votre activité.">
          <textarea id="description" rows={4} className={INPUT} value={d.description ?? ""} onChange={(e) => set("description", textOrNull(e.target.value))} />
        </Field>
        <Field label="Langues de travail">
          <div className="flex flex-wrap gap-3 text-sm">
            {LANGUAGES.map(([code, label]) => (
              <label key={code} className="inline-flex items-center gap-1">
                <input
                  type="checkbox"
                  checked={(d.languages ?? []).includes(code)}
                  onChange={(e) =>
                    set("languages", e.target.checked ? [...(d.languages ?? []), code] : (d.languages ?? []).filter((x) => x !== code))
                  }
                />
                {label}
              </label>
            ))}
          </div>
        </Field>
      </SectionCard>
    </>
  );
}

const SIRENE_FIELDS: { id: "name" | "siret" | "legal_form" | "naf_code" | "size_band" | "headquarters"; label: string }[] = [
  { id: "name", label: "Raison sociale" },
  { id: "siret", label: "SIRET du siège" },
  { id: "legal_form", label: "Catégorie juridique (code INSEE)" },
  { id: "naf_code", label: "Code NAF" },
  { id: "size_band", label: "Catégorie d'entreprise" },
  { id: "headquarters", label: "Adresse du siège (code postal, commune)" },
];

function sireneValue(s: SireneSuggestion, id: (typeof SIRENE_FIELDS)[number]["id"]): string | null {
  if (id === "headquarters") {
    return s.headquarters_postal_code || s.headquarters_city ? `${s.headquarters_postal_code ?? ""} ${s.headquarters_city ?? ""}`.trim() : null;
  }
  return (s[id] as string | null | undefined) ?? null;
}

function SireneLookup({ siren, onSiren }: { siren: string; onSiren: (v: string) => void }) {
  const { state, reload, flush } = useWizard();
  const [suggestion, setSuggestion] = useState<SireneSuggestion | null>(null);
  const [checked, setChecked] = useState<string[]>([]);
  const [problem, setProblem] = useState<Problem | null>(null);
  const [pending, setPending] = useState(false);

  async function lookup() {
    setPending(true);
    setProblem(null);
    const res = await settle(api.GET("/api/v1/sirene/{siren}", { params: { path: { siren } } }));
    setPending(false);
    if (!res.ok) return setProblem(res.problem);
    setSuggestion(res.data);
    setChecked(SIRENE_FIELDS.filter((f) => sireneValue(res.data, f.id)).map((f) => f.id));
  }

  async function apply() {
    if (!suggestion || !checked.length) return;
    setPending(true);
    // Le brouillon est enregistré avant : sinon il écraserait ensuite les champs SIRENE
    if (!(await flush())) {
      setPending(false);
      return setProblem({ title: "Corrigez d'abord les champs invalides de l'identité", status: 0 });
    }
    const res = await settle(
      api.POST("/api/v1/companies/{company_id}/sirene/apply", {
        params: { path: { company_id: state.company_id } },
        body: { siren: suggestion.siren, fields: checked as SireneApplyFields },
      }),
    );
    setPending(false);
    if (!res.ok) return setProblem(res.problem);
    await reload(res.data);
  }

  return (
    <SectionCard title="Préremplir depuis SIRENE" aside={<Badge tone="info">Données publiques</Badge>}>
      <div className="flex flex-wrap items-end gap-2">
        <Field label="SIREN" htmlFor="siren" badge={<ProvenanceBadge field="siren" />}>
          <input id="siren" inputMode="numeric" maxLength={9} className={`${INPUT} w-40`} value={siren} onChange={(e) => onSiren(e.target.value.replace(/\D/g, ""))} />
        </Field>
        <button type="button" className={BTN_SECONDARY} disabled={!/^\d{9}$/.test(siren) || pending} onClick={() => void lookup()}>
          {pending ? "Recherche…" : "Rechercher dans SIRENE"}
        </button>
      </div>
      {problem ? <ProblemPanel problem={problem} context="SIRENE" /> : null}
      {suggestion ? (
        <div className="space-y-3 rounded-md border border-slate-200 p-3 text-sm">
          <p>
            Cochez les informations à reprendre. Rien n&apos;est enregistré sans votre confirmation.{" "}
            {!suggestion.active ? <Badge tone="warning">Entreprise fermée dans SIRENE</Badge> : null}
          </p>
          <ul className="space-y-1">
            {SIRENE_FIELDS.map((f) => {
              const value = sireneValue(suggestion, f.id);
              return (
                <li key={f.id}>
                  <label className={`flex items-start gap-2 ${value ? "" : "text-slate-400"}`}>
                    <input
                      type="checkbox"
                      disabled={!value}
                      checked={checked.includes(f.id)}
                      onChange={(e) => setChecked((c) => (e.target.checked ? [...c, f.id] : c.filter((x) => x !== f.id)))}
                    />
                    <span>
                      <span className="font-medium">{f.label} :</span> {value ?? "non diffusé ou inconnu"}
                    </span>
                  </label>
                </li>
              );
            })}
          </ul>
          <p className="text-xs text-slate-600">{suggestion.naf_note}</p>
          <button type="button" className={BTN_PRIMARY} disabled={!checked.length || pending} onClick={() => void apply()}>
            Appliquer les champs cochés
          </button>
        </div>
      ) : null}
    </SectionCard>
  );
}

type SireneApplyFields = ("name" | "siret" | "legal_form" | "naf_code" | "size_band" | "headquarters")[];

// --- 2. Domaines ------------------------------------------------------------------------

type Domains = OnboardingState["domains"];

export function DomainsStep() {
  const { state, descriptors } = useWizard();
  const [d, setD] = useState<Domains>(state.domains);
  const [filter, setFilter] = useState("");
  useAutosave(d, (x) => ({ step: "domains", data: x }));
  const sectors = d.sectors ?? [];
  const shown = descriptors.filter((x) => x.label.toLowerCase().includes(filter.toLowerCase())).slice(0, 60);

  return (
    <>
      <SectionCard title="Domaines d'activité" aside={<span className="text-sm text-slate-600">{sectors.length} choisi(s)</span>}>
        <p className="text-sm text-slate-600">
          Vocabulaire des descripteurs BOAMP réellement présents dans les avis collectés (entre parenthèses : nombre d&apos;avis).
        </p>
        {sectors.length ? (
          <div className="flex flex-wrap gap-1">
            {sectors.map((s) => (
              <button
                key={s}
                type="button"
                onClick={() => setD({ ...d, sectors: sectors.filter((x) => x !== s) })}
                className="rounded bg-indigo-600 px-2 py-0.5 text-xs text-white"
                aria-label={`Retirer ${s}`}
              >
                {s} ×
              </button>
            ))}
          </div>
        ) : null}
        <input className={INPUT} placeholder="Filtrer les domaines (ex. informatique, site, nettoyage)" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filtrer les domaines" />
        <ul className="grid max-h-72 gap-1 overflow-y-auto sm:grid-cols-2">
          {shown.map((x) => (
            <li key={x.label}>
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={sectors.includes(x.label)}
                  onChange={(e) => setD({ ...d, sectors: e.target.checked ? [...sectors, x.label] : sectors.filter((s) => s !== x.label) })}
                />
                {x.label} <span className="text-xs text-slate-500">({x.tenders})</span>
              </label>
            </li>
          ))}
        </ul>
      </SectionCard>
      <SectionCard title="Spécialités et types de marchés">
        <Field label="Sous-domaines ou spécialités" hint="Vos propres mots : « accessibilité RGAA », « Drupal », « maintenance applicative »…">
          <TagInput values={d.sub_sectors ?? []} onChange={(v) => setD({ ...d, sub_sectors: v })} />
        </Field>
        <Field label="Types de marchés recherchés">
          <div className="flex flex-wrap gap-4 text-sm">
            {CONTRACT_TYPES.map(([v, l]) => (
              <label key={v} className="inline-flex items-center gap-1">
                <input
                  type="checkbox"
                  checked={(d.contract_types ?? []).includes(v)}
                  onChange={(e) =>
                    setD({
                      ...d,
                      contract_types: e.target.checked ? [...(d.contract_types ?? []), v] : (d.contract_types ?? []).filter((x) => x !== v),
                    })
                  }
                />
                {l}
              </label>
            ))}
          </div>
        </Field>
      </SectionCard>
    </>
  );
}

// --- 3. Prestations ---------------------------------------------------------------------

type Service = { name: string; description: string | null; deliverables: string[]; technologies: string[]; keywords: string[] };
const EMPTY_SERVICE: Service = { name: "", description: null, deliverables: [], technologies: [], keywords: [] };

export function ServicesStep() {
  const { state } = useWizard();
  const [items, setItems] = useState<Service[]>(
    state.services.map((s) => ({
      name: s.name,
      description: s.description ?? null,
      deliverables: s.deliverables ?? [],
      technologies: s.technologies ?? [],
      keywords: s.keywords ?? [],
    })),
  );
  const valid = items.every((s) => s.name.trim().length > 0);
  useAutosave(items, (x) => ({ step: "services", data: { services: x } }), valid);
  const update = (i: number, patch: Partial<Service>) => setItems((xs) => xs.map((s, j) => (j === i ? { ...s, ...patch } : s)));

  return (
    <>
      {items.length === 0 ? (
        <p className="rounded-md bg-amber-50 p-3 text-sm text-amber-950 ring-1 ring-amber-200">
          Ajoutez au moins une prestation (ou un domaine à l&apos;étape précédente) : c&apos;est ce que le moteur compare aux appels d&apos;offres.
        </p>
      ) : null}
      {items.map((s, i) => (
        <SectionCard
          key={i}
          title={s.name || `Prestation ${i + 1}`}
          aside={
            <button type="button" className="text-sm text-rose-700 hover:underline" onClick={() => setItems((xs) => xs.filter((_, j) => j !== i))}>
              Supprimer
            </button>
          }
        >
          <Field label="Nom de la prestation" required htmlFor={`sv-name-${i}`}>
            <input id={`sv-name-${i}`} className={INPUT} value={s.name} onChange={(e) => update(i, { name: e.target.value })} aria-invalid={!s.name.trim()} />
          </Field>
          <Field label="Description" htmlFor={`sv-desc-${i}`} hint="Ce que vous faites concrètement, pour qui, avec quelle méthode.">
            <textarea id={`sv-desc-${i}`} rows={3} className={INPUT} value={s.description ?? ""} onChange={(e) => update(i, { description: textOrNull(e.target.value) })} />
          </Field>
          <div className="grid gap-4 md:grid-cols-3">
            <Field label="Livrables">
              <TagInput values={s.deliverables} onChange={(v) => update(i, { deliverables: v })} />
            </Field>
            <Field label="Technologies">
              <TagInput values={s.technologies} onChange={(v) => update(i, { technologies: v })} />
            </Field>
            <Field label="Mots-clés">
              <TagInput values={s.keywords} onChange={(v) => update(i, { keywords: v })} />
            </Field>
          </div>
        </SectionCard>
      ))}
      <button type="button" className={BTN_SECONDARY} onClick={() => setItems((xs) => [...xs, { ...EMPTY_SERVICE }])} disabled={items.length >= 30}>
        + Ajouter une prestation
      </button>
    </>
  );
}

// --- 4. Compétences ---------------------------------------------------------------------

type DeclaredSkill = { label: string; level: "notions" | "confirmed" | "expert" | null };
const LEVELS = [
  ["", "Niveau non précisé"],
  ["notions", "Notions"],
  ["confirmed", "Confirmé"],
  ["expert", "Expert"],
] as const;

export function SkillsStep() {
  const { state } = useWizard();
  const derived = state.skills.filter((s) => s.kind !== "declared");
  const [declared, setDeclared] = useState<DeclaredSkill[]>(
    state.skills.filter((s) => s.kind === "declared").map((s) => ({ label: s.label, level: (s.level ?? null) as DeclaredSkill["level"] })),
  );
  const [validated, setValidated] = useState<string[]>(derived.filter((s) => s.validated).map((s) => s.id));
  const draft = { declared, validated };
  useAutosave(draft, (x) => ({ step: "skills", data: { declared: x.declared, validated_ids: x.validated } }), declared.every((s) => s.label.trim()));

  return (
    <>
      <SectionCard title="Compétences déclarées">
        {declared.map((s, i) => (
          <div key={i} className="flex flex-wrap items-end gap-2">
            <div className="min-w-60 flex-1">
              <Field label={`Compétence ${i + 1}`} required htmlFor={`sk-${i}`}>
                <input
                  id={`sk-${i}`}
                  className={INPUT}
                  value={s.label}
                  onChange={(e) => setDeclared((xs) => xs.map((x, j) => (j === i ? { ...x, label: e.target.value } : x)))}
                />
              </Field>
            </div>
            <select
              aria-label="Niveau"
              className={`${INPUT} w-48`}
              value={s.level ?? ""}
              onChange={(e) => setDeclared((xs) => xs.map((x, j) => (j === i ? { ...x, level: (e.target.value || null) as DeclaredSkill["level"] } : x)))}
            >
              {LEVELS.map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </select>
            <button type="button" className="pb-2 text-sm text-rose-700 hover:underline" onClick={() => setDeclared((xs) => xs.filter((_, j) => j !== i))}>
              Retirer
            </button>
          </div>
        ))}
        <button type="button" className={BTN_SECONDARY} onClick={() => setDeclared((xs) => [...xs, { label: "", level: null }])}>
          + Ajouter une compétence
        </button>
      </SectionCard>
      <SectionCard title="Compétences déduites de vos marchés remportés">
        {derived.length ? (
          <>
            <p className="text-sm text-slate-600">
              Issues des avis d&apos;attribution BOAMP importés (descripteurs et codes CPV). Cochez celles que vous confirmez.
            </p>
            <ul className="space-y-1 text-sm">
              {derived.map((s) => (
                <li key={s.id}>
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={validated.includes(s.id)}
                      onChange={(e) => setValidated((v) => (e.target.checked ? [...v, s.id] : v.filter((x) => x !== s.id)))}
                    />
                    <span>{s.label}</span>
                    <span className="text-xs text-slate-500">— {s.source}</span>
                  </label>
                </li>
              ))}
            </ul>
          </>
        ) : (
          <p className="text-sm text-slate-600">Aucune pour l&apos;instant : importez vos marchés remportés à l&apos;étape « Références ».</p>
        )}
      </SectionCard>
    </>
  );
}

// --- 5. Localisation --------------------------------------------------------------------

type Loc = {
  kind: "headquarters" | "agency" | "intervention_zone";
  label: string | null;
  department: string | null;
  postal_code: string | null;
  city: string | null;
  radius_km: number | null;
};
type Locations = { locations: Loc[]; nationwide: boolean | null; remote_ok: boolean | null; travel_ok: boolean | null };

function locValid(l: Loc): boolean {
  if (l.department && !DEPARTMENT_RE.test(l.department)) return false;
  if (l.postal_code && !/^\d{5}$/.test(l.postal_code)) return false;
  if (l.kind === "intervention_zone" && !l.department) return false;
  return true;
}

export function LocationsStep() {
  const { state } = useWizard();
  const [d, setD] = useState<Locations>({
    locations: state.locations
      .filter((l) => l.source === "declared")
      .map((l) => ({
        kind: l.kind as Loc["kind"],
        label: l.label ?? null,
        department: l.department ?? null,
        postal_code: l.postal_code ?? null,
        city: l.city ?? null,
        radius_km: l.radius_km ?? null,
      })),
    nationwide: state.nationwide ?? null,
    remote_ok: state.remote_ok ?? null,
    travel_ok: state.travel_ok ?? null,
  });
  const sireneHq = state.locations.find((l) => l.kind === "headquarters" && l.source !== "declared");
  const declaredHq = d.locations.some((l) => l.kind === "headquarters");
  const valid = d.locations.every(locValid) && d.locations.filter((l) => l.kind === "headquarters").length + (sireneHq ? 1 : 0) <= 1;
  useAutosave(d, (x) => ({ step: "locations", data: x }), valid);
  const setLoc = (i: number, patch: Partial<Loc>) => setD((x) => ({ ...x, locations: x.locations.map((l, j) => (j === i ? { ...l, ...patch } : l)) }));
  const add = (kind: Loc["kind"]) =>
    setD((x) => ({ ...x, locations: [...x.locations, { kind, label: null, department: null, postal_code: null, city: null, radius_km: null }] }));
  const remove = (i: number) => setD((x) => ({ ...x, locations: x.locations.filter((_, j) => j !== i) }));

  const rows = (kind: Loc["kind"]) =>
    d.locations
      .map((l, i) => [l, i] as const)
      .filter(([l]) => l.kind === kind)
      .map(([l, i]) => (
        <div key={i} className="grid items-end gap-2 sm:grid-cols-[1fr_7rem_8rem_1fr_auto]">
          <Field label="Libellé" htmlFor={`loc-label-${i}`}>
            <input id={`loc-label-${i}`} className={INPUT} value={l.label ?? ""} onChange={(e) => setLoc(i, { label: textOrNull(e.target.value) })} />
          </Field>
          <Field label="Département" required={kind === "intervention_zone"} htmlFor={`loc-dep-${i}`}>
            <input
              id={`loc-dep-${i}`}
              className={INPUT}
              placeholder="75, 2A, 971"
              value={l.department ?? ""}
              aria-invalid={!locValid(l)}
              onChange={(e) => setLoc(i, { department: textOrNull(normalizeDepartment(e.target.value)) })}
            />
          </Field>
          {kind === "intervention_zone" ? (
            <Field label="Rayon (km)" htmlFor={`loc-r-${i}`}>
              <input id={`loc-r-${i}`} type="number" min={1} max={1000} className={INPUT} value={l.radius_km ?? ""} onChange={(e) => setLoc(i, { radius_km: e.target.value ? Number(e.target.value) : null })} />
            </Field>
          ) : (
            <Field label="Code postal" htmlFor={`loc-cp-${i}`}>
              <input id={`loc-cp-${i}`} inputMode="numeric" className={INPUT} value={l.postal_code ?? ""} onChange={(e) => setLoc(i, { postal_code: textOrNull(e.target.value) })} />
            </Field>
          )}
          {kind === "intervention_zone" ? (
            <span />
          ) : (
            <Field label="Commune" htmlFor={`loc-city-${i}`}>
              <input id={`loc-city-${i}`} className={INPUT} value={l.city ?? ""} onChange={(e) => setLoc(i, { city: textOrNull(e.target.value) })} />
            </Field>
          )}
          <button type="button" className="pb-2 text-sm text-rose-700 hover:underline" onClick={() => remove(i)}>
            Retirer
          </button>
        </div>
      ));

  return (
    <>
      <SectionCard title="Zones d'intervention" aside={<Badge tone="info">Utilisées par le score géographique</Badge>}>
        <p className="text-sm text-slate-600">Où intervenez-vous réellement ? Distinct de votre adresse administrative.</p>
        <label className="flex items-center gap-2 text-sm font-medium">
          <input type="checkbox" checked={d.nationwide === true} onChange={(e) => setD({ ...d, nationwide: e.target.checked ? true : null })} />
          Partout en France
        </label>
        {rows("intervention_zone")}
        <button type="button" className={BTN_SECONDARY} onClick={() => add("intervention_zone")}>
          + Ajouter une zone
        </button>
      </SectionCard>
      <SectionCard title="Siège et agences">
        {sireneHq ? (
          <p className="text-sm text-slate-700">
            Siège (SIRENE) : {sireneHq.postal_code} {sireneHq.city} — département {sireneHq.department} <Badge>SIRENE</Badge>
          </p>
        ) : null}
        {rows("headquarters")}
        {!sireneHq && !declaredHq ? (
          <button type="button" className={BTN_SECONDARY} onClick={() => add("headquarters")}>
            + Indiquer le siège
          </button>
        ) : null}
        {rows("agency")}
        <button type="button" className={BTN_SECONDARY} onClick={() => add("agency")}>
          + Ajouter une agence
        </button>
      </SectionCard>
      <SectionCard title="Mode d'intervention">
        <Field label="Travail à distance possible">
          <TriState name="remote" value={d.remote_ok} onChange={(v) => setD({ ...d, remote_ok: v })} />
        </Field>
        <Field label="Déplacements possibles">
          <TriState name="travel" value={d.travel_ok} onChange={(v) => setD({ ...d, travel_ok: v })} />
        </Field>
      </SectionCard>
    </>
  );
}
