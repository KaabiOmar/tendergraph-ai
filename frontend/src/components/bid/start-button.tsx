"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, settle, type Problem } from "@/lib/api/client";
import { BTN_PRIMARY } from "../actions";
import { ProblemPanel } from "../ui";

/** Crée (ou rouvre) le dossier de candidature de cet appel d'offres. */
export function StartApplicationButton({ tenderId }: { tenderId: string }) {
  const router = useRouter();
  const [pending, setPending] = useState(false);
  const [problem, setProblem] = useState<Problem | null>(null);
  return (
    <div className="space-y-2">
      <button
        type="button"
        className={BTN_PRIMARY}
        disabled={pending}
        onClick={async () => {
          setPending(true);
          const res = await settle(
            api.POST("/api/v1/applications", { body: { tender_id: tenderId } }),
          );
          if (!res.ok) {
            setPending(false);
            return setProblem(res.problem);
          }
          router.push(`/candidatures/${res.data.id}`);
        }}
      >
        {pending ? "Ouverture…" : "Préparer une candidature"}
      </button>
      {problem ? (
        <ProblemPanel problem={problem} context="Dossier non créé" />
      ) : null}
    </div>
  );
}
