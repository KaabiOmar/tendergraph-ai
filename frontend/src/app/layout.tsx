import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { MainNav, MainNavFallback } from "@/components/nav";
import { SCORE_NOTICE } from "@/lib/labels";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "TenderGraph AI", template: "%s · TenderGraph AI" },
  description: "Découverte d'appels d'offres publics (BOAMP, TED) pertinents pour les compétences d'une PME.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="fr" className="h-full antialiased">
      <body className="flex min-h-full flex-col">
        <a href="#contenu" className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-white focus:px-3 focus:py-2 focus:shadow">
          Aller au contenu
        </a>
        <header className="sticky top-0 z-10 border-b border-slate-200 bg-white/95 backdrop-blur">
          <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3">
            <Link href="/" className="text-lg font-semibold tracking-tight text-slate-900">
              TenderGraph <span className="text-indigo-700">AI</span>
            </Link>
            <Suspense fallback={<MainNavFallback />}>
              <MainNav />
            </Suspense>
          </div>
        </header>
        <main id="contenu" className="mx-auto w-full max-w-7xl flex-1 px-4 py-6">
          {children}
        </main>
        <footer className="border-t border-slate-200 bg-white">
          <div className="mx-auto max-w-7xl space-y-1 px-4 py-4 text-xs text-slate-600">
            <p>
              Avis issus du BOAMP (Bulletin officiel des annonces des marchés publics, données publiques de la DILA) et de TED
              (Tenders Electronic Daily, © Union européenne). Un avis publié aux deux n&apos;apparaît qu&apos;une fois. Seul l&apos;avis
              officiel fait foi : vérifiez toujours le dossier de consultation avant de candidater.
            </p>
            <p>{SCORE_NOTICE} Une information absente de l&apos;avis est indiquée « Non renseigné » ou « À vérifier ».</p>
          </div>
        </footer>
      </body>
    </html>
  );
}
