"use client";

export default function ErrorPage({ error, retry }: { error: unknown; retry: () => void }) {
  const digest = error instanceof Error && "digest" in error ? String((error as Error & { digest?: string }).digest ?? "") : "";
  return (
    <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-6 text-sm text-rose-900">
      <h1 className="text-lg font-semibold">Une erreur inattendue est survenue</h1>
      <p className="mt-1">La page n&apos;a pas pu être affichée. Vérifiez que l&apos;API est démarrée puis réessayez.</p>
      {digest ? <p className="mt-2 font-mono text-xs">Référence : {digest}</p> : null}
      <button type="button" onClick={() => retry()} className="mt-4 rounded-md bg-rose-800 px-3 py-1.5 font-medium text-white hover:bg-rose-900">
        Réessayer
      </button>
    </div>
  );
}
