"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  { href: "/", label: "Vue d'ensemble" },
  { href: "/opportunites", label: "Opportunités" },
  { href: "/pipeline", label: "Pipeline" },
  { href: "/profil", label: "Profil entreprise" },
];

export function MainNav() {
  const pathname = usePathname();
  return (
    <nav aria-label="Navigation principale">
      <ul className="flex flex-wrap gap-1 text-sm">
        {LINKS.map((l) => {
          const active = l.href === "/" ? pathname === "/" : pathname === l.href || pathname.startsWith(`${l.href}/`);
          return (
            <li key={l.href}>
              <Link
                href={l.href}
                aria-current={active ? "page" : undefined}
                className={`block rounded-md px-3 py-1.5 font-medium ${active ? "bg-indigo-50 text-indigo-900" : "text-slate-700 hover:bg-slate-100 hover:text-slate-900"}`}
              >
                {l.label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

/** Repli statique (sans état actif) pendant le rendu en flux. */
export function MainNavFallback() {
  return (
    <nav aria-label="Navigation principale">
      <ul className="flex flex-wrap gap-1 text-sm">
        {LINKS.map((l) => (
          <li key={l.href}>
            <Link href={l.href} className="block rounded-md px-3 py-1.5 font-medium text-slate-700 hover:bg-slate-100">
              {l.label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
