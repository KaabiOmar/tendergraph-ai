import Link from "next/link";

export default function NotFound() {
  return (
    <div className="mx-auto max-w-lg rounded-lg border border-slate-200 bg-white p-6 text-center shadow-sm">
      <h1 className="text-xl font-semibold text-slate-900">Page introuvable</h1>
      <p className="mt-2 text-sm text-slate-600">
        Cette page ou cette recommandation n&apos;existe pas (ou plus : les recommandations changent à chaque nouveau matching).
      </p>
      <p className="mt-4 flex justify-center gap-4 text-sm">
        <Link href="/" className="font-medium text-indigo-700 underline">Vue d&apos;ensemble</Link>
        <Link href="/opportunites" className="font-medium text-indigo-700 underline">Opportunités</Link>
      </p>
    </div>
  );
}
