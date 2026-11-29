import createClient from "openapi-fetch";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { settle, type Me } from "./client";
import type { paths } from "./schema";

export const SESSION_COOKIE = "tg_session";
const API_INTERNAL_URL = (process.env.API_INTERNAL_URL || "http://localhost:8000").replace(/\/+$/, "");

/** Client typé pour les Server Components : transmet le cookie de session à FastAPI. */
export async function serverApi() {
  const store = await cookies();
  const session = store.get(SESSION_COOKIE);
  return createClient<paths>({
    baseUrl: API_INTERNAL_URL,
    headers: session ? { cookie: `${SESSION_COOKIE}=${session.value}` } : {},
  });
}

/**
 * Utilisateur connecté, sinon redirection vers la connexion. Par défaut, un profil
 * dont l'onboarding n'est pas terminé est renvoyé vers le wizard.
 */
export async function requireUser({ allowIncompleteProfile = false } = {}): Promise<Me> {
  const api = await serverApi();
  const res = await settle(api.GET("/api/v1/auth/me"));
  if (!res.ok) {
    if (res.problem.status === 401) redirect("/connexion");
    throw new Error(`${res.problem.title} — ${res.problem.detail ?? ""}`);
  }
  if (!allowIncompleteProfile && !res.data.onboarding_completed) redirect("/onboarding");
  return res.data;
}
