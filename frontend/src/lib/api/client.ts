import createClient from "openapi-fetch";
import type { components, paths } from "./schema";

/** Types générés depuis le contrat OpenAPI (`npm run gen:api`) — jamais écrits à la main. */
export type Schemas = components["schemas"];
export type DashboardOut = Schemas["DashboardOut"];
export type RecommendationItem = Schemas["RecommendationItem"];
export type RecommendationDetail = Schemas["RecommendationDetail"];
export type RecommendationPage = Schemas["RecommendationPage"];
export type MatchScore = Schemas["MatchScore"];
export type MatchRunInfo = Schemas["MatchRunInfo"];
export type CompanyProfile = Schemas["CompanyProfile"];
export type Opportunity = Schemas["Opportunity"];
export type OpportunityPage = Schemas["OpportunityPage"];
export type OpportunityStatus = Opportunity["status"];
export type FeedbackValue = NonNullable<Schemas["FeedbackRequest"]["label"]>;
export type TenderSummary = Schemas["TenderSummary"];

export type Me = Schemas["Me"];
export type OnboardingState = Schemas["OnboardingState"];
export type Completeness = Schemas["Completeness"];
export type SireneSuggestion = Schemas["SireneSuggestion"];
export type AwardCandidate = Schemas["AwardCandidate"];
export type Descriptor = Schemas["Descriptor"];

/**
 * Client du navigateur : même origine, Next.js relaie `/api/v1/*` vers FastAPI
 * (`next.config.ts`). Les Server Components utilisent `serverApi()` (`./server`),
 * qui transmet le cookie de session.
 */
export const api = createClient<paths>({ baseUrl: "", credentials: "same-origin" });

/**
 * Erreur renvoyée par l'API au format `application/problem+json`
 * (RFC 9457 : type, title, status, detail, request_id).
 * Ce format n'est pas décrit dans le contrat OpenAPI (seul le 422 l'est),
 * d'où cette forme minimale lue de façon défensive.
 */
export type Problem = {
  type?: string;
  title: string;
  status: number;
  detail?: string;
  request_id?: string;
};

export type ApiResult<T> = { ok: true; data: T } | { ok: false; problem: Problem };

function str(value: unknown): string | undefined {
  return typeof value === "string" && value.length > 0 ? value : undefined;
}

export function toProblem(error: unknown, response?: Response): Problem {
  const status = response?.status ?? 0;
  const requestId = response?.headers.get("x-request-id") ?? undefined;
  if (error && typeof error === "object") {
    const e = error as Record<string, unknown>;
    // 422 FastAPI natif : `detail` est une liste d'erreurs de validation.
    const detail = Array.isArray(e.detail)
      ? e.detail
          .map((d) => (d && typeof d === "object" ? str((d as Record<string, unknown>).msg) : undefined))
          .filter(Boolean)
          .join(" ; ")
      : str(e.detail);
    return {
      type: str(e.type),
      title: str(e.title) ?? response?.statusText ?? "Erreur de l'API",
      status: typeof e.status === "number" ? e.status : status,
      detail,
      request_id: str(e.request_id) ?? requestId,
    };
  }
  if (error instanceof Error) {
    return {
      title: "API injoignable",
      status,
      detail: error.message,
      request_id: requestId,
    };
  }
  return {
    title: response?.statusText || "Erreur de l'API",
    status,
    detail: str(error),
    request_id: requestId,
  };
}

/** Transforme une réponse openapi-fetch (ou une exception réseau) en résultat explicite. */
export async function settle<T>(
  call: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<ApiResult<T>> {
  try {
    const { data, error, response } = await call;
    if (response.ok && data !== undefined) return { ok: true, data };
    return { ok: false, problem: toProblem(error, response) };
  } catch (e) {
    return { ok: false, problem: toProblem(e instanceof Error ? e : new Error(String(e))) };
  }
}
