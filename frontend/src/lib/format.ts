const TZ = "Europe/Paris";

const dateFmt = new Intl.DateTimeFormat("fr-FR", { timeZone: TZ, day: "2-digit", month: "2-digit", year: "numeric" });
const dateTimeFmt = new Intl.DateTimeFormat("fr-FR", {
  timeZone: TZ,
  day: "2-digit",
  month: "2-digit",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});
const eurFmt = new Intl.NumberFormat("fr-FR", { style: "currency", currency: "EUR", maximumFractionDigits: 0 });
const intFmt = new Intl.NumberFormat("fr-FR");
const pctFmt = new Intl.NumberFormat("fr-FR", { style: "percent", maximumFractionDigits: 0 });
const decFmt = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 3 });

export const NON_RENSEIGNE = "Non renseigné";
export const A_VERIFIER = "À vérifier";

/** Date calendaire `YYYY-MM-DD` (sans heure) : affichée telle quelle, sans décalage de fuseau. */
export function formatDay(value: string | null | undefined): string {
  if (!value) return NON_RENSEIGNE;
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (m) return `${m[3]}/${m[2]}/${m[1]}`;
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? NON_RENSEIGNE : dateFmt.format(d);
}

/** Horodatage ISO converti en heure de Paris. */
export function formatDateTime(value: string | null | undefined): string {
  if (!value) return NON_RENSEIGNE;
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? NON_RENSEIGNE : dateTimeFmt.format(d).replace(" ", " à ");
}

/** Jour calendaire (Europe/Paris) d'un horodatage, au format `YYYY-MM-DD`, pour filtrer. */
export function parisDayKey(value: string | null | undefined): string | null {
  if (!value) return null;
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return null;
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit" })
    .formatToParts(d)
    .reduce<Record<string, string>>((acc, p) => ({ ...acc, [p.type]: p.value }), {});
  return `${parts.year}-${parts.month}-${parts.day}`;
}

export function formatEur(value: number | null | undefined): string {
  return value === null || value === undefined ? NON_RENSEIGNE : eurFmt.format(value);
}

export function formatInt(value: number): string {
  return intFmt.format(value);
}

export function formatPct(value: number): string {
  return pctFmt.format(value);
}

export function formatDecimal(value: number): string {
  return decFmt.format(value);
}
