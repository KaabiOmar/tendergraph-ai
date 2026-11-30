import type { OpportunityStatus } from "./api/client";

export const PIPELINE_STATUSES: { value: OpportunityStatus; label: string }[] = [
  { value: "new", label: "Nouveau" },
  { value: "to_analyze", label: "À analyser" },
  { value: "relevant", label: "Pertinent" },
  { value: "preparing", label: "Candidature en préparation" },
  { value: "ready", label: "Candidature prête" },
  { value: "submitted", label: "Candidature déposée" },
  { value: "won", label: "Gagné" },
  { value: "lost", label: "Perdu" },
  { value: "dismissed", label: "Écarté" },
];

export function statusLabel(status: OpportunityStatus): string {
  return PIPELINE_STATUSES.find((s) => s.value === status)?.label ?? status;
}

/** Publication officielle d'un avis : BOAMP (France) ou TED (Journal officiel de l'UE). */
export function sourceLabel(source: string | null | undefined): string {
  return source === "ted" ? "TED (JOUE)" : "BOAMP";
}

export function skillKindLabel(kind: string): string {
  if (kind === "descriptor") return "Descripteur BOAMP";
  if (kind === "cpv") return "Code CPV";
  return kind;
}

export const RUN_STATUS_LABELS: Record<string, string> = {
  queued: "En file d'attente",
  running: "En cours",
  succeeded: "Terminé",
  failed: "Échec",
};

export const SCORE_NOTICE =
  "Score de pertinence relatif — ni une probabilité de gain, ni une garantie d'éligibilité.";
