"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState, type FormEvent } from "react";
import { api, settle, type Problem } from "@/lib/api/client";
import { BTN_PRIMARY } from "./actions";
import { Field, INPUT } from "./forms";
import { ProblemPanel } from "./ui";

function safeNext(raw: string | null): string {
  // Redirection interne uniquement : l'URL résolue doit rester sur la même origine
  // (« //hôte », « /\hôte » ou une URL absolue sont refusés).
  if (!raw || !raw.startsWith("/")) return "/";
  try {
    const url = new URL(raw, window.location.origin);
    return url.origin === window.location.origin ? `${url.pathname}${url.search}${url.hash}` : "/";
  } catch {
    return "/";
  }
}

export function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const [problem, setProblem] = useState<Problem | null>(null);
  const [pending, setPending] = useState(false);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    setPending(true);
    setProblem(null);
    const res = await settle(
      api.POST("/api/v1/auth/login", { body: { email: String(form.get("email")), password: String(form.get("password")) } }),
    );
    setPending(false);
    if (!res.ok) return setProblem(res.problem);
    router.replace(res.data.onboarding_completed ? safeNext(params.get("suite")) : "/onboarding");
    router.refresh();
  }

  return (
    <form onSubmit={submit} className="space-y-4" noValidate={false}>
      <Field label="Adresse e-mail" required htmlFor="email">
        <input id="email" name="email" type="email" autoComplete="email" required className={INPUT} />
      </Field>
      <Field label="Mot de passe" required htmlFor="password">
        <input id="password" name="password" type="password" autoComplete="current-password" required className={INPUT} />
      </Field>
      {problem ? <ProblemPanel problem={problem} context="Connexion impossible" /> : null}
      <button type="submit" disabled={pending} className={`${BTN_PRIMARY} w-full`}>
        {pending ? "Connexion…" : "Se connecter"}
      </button>
      <p className="text-sm text-slate-600">
        Pas encore de compte ?{" "}
        <Link href="/inscription" className="font-medium text-indigo-700 underline">
          Créer un compte
        </Link>
      </p>
    </form>
  );
}

export function SignupForm() {
  const router = useRouter();
  const [problem, setProblem] = useState<Problem | null>(null);
  const [pending, setPending] = useState(false);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const password = String(form.get("password"));
    if (password !== String(form.get("confirm"))) {
      return setProblem({ title: "Les deux mots de passe diffèrent", status: 0 });
    }
    setPending(true);
    setProblem(null);
    const res = await settle(
      api.POST("/api/v1/auth/signup", {
        body: {
          email: String(form.get("email")),
          password,
          organization_name: String(form.get("organization")),
          display_name: String(form.get("name") || "") || null,
        },
      }),
    );
    setPending(false);
    if (!res.ok) return setProblem(res.problem);
    router.replace("/onboarding");
    router.refresh();
  }

  return (
    <form onSubmit={submit} className="space-y-4">
      <Field label="Nom de l'entreprise" required htmlFor="organization">
        <input id="organization" name="organization" required minLength={2} maxLength={200} className={INPUT} autoComplete="organization" />
      </Field>
      <Field label="Votre nom" htmlFor="name">
        <input id="name" name="name" maxLength={200} className={INPUT} autoComplete="name" />
      </Field>
      <Field label="Adresse e-mail professionnelle" required htmlFor="email">
        <input id="email" name="email" type="email" required className={INPUT} autoComplete="email" />
      </Field>
      <Field label="Mot de passe" required htmlFor="password" hint="12 caractères minimum.">
        <input id="password" name="password" type="password" required minLength={12} maxLength={128} className={INPUT} autoComplete="new-password" />
      </Field>
      <Field label="Confirmer le mot de passe" required htmlFor="confirm">
        <input id="confirm" name="confirm" type="password" required minLength={12} maxLength={128} className={INPUT} autoComplete="new-password" />
      </Field>
      {problem ? <ProblemPanel problem={problem} context="Inscription impossible" /> : null}
      <button type="submit" disabled={pending} className={`${BTN_PRIMARY} w-full`}>
        {pending ? "Création…" : "Créer mon compte"}
      </button>
      <p className="text-sm text-slate-600">
        Déjà inscrit ?{" "}
        <Link href="/connexion" className="font-medium text-indigo-700 underline">
          Se connecter
        </Link>
      </p>
    </form>
  );
}

export function LogoutButton() {
  const router = useRouter();
  const [pending, setPending] = useState(false);
  return (
    <button
      type="button"
      disabled={pending}
      onClick={async () => {
        setPending(true);
        await settle(api.POST("/api/v1/auth/logout"));
        router.replace("/connexion");
        router.refresh();
      }}
      className="rounded-md px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-100"
    >
      {pending ? "Déconnexion…" : "Se déconnecter"}
    </button>
  );
}
