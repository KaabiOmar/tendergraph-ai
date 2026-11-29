"""Rédaction des sections à partir des seules données vérifiées (§9.8, §9.13, §10.6).

Aucune capacité, référence, certification ou méthode n'est inventée : chaque
phrase vient du profil validé de l'entreprise, de ses marchés remportés ou de
l'avis officiel, et la section cite ces sources. Ce qui manque devient un champ
visible « [À COMPLÉTER : ...] », jamais un texte plausible.

La rédaction assistée par un LLM pourra s'ajouter derrière l'interface
`SectionGenerator` (ADR-0008), avec les mêmes sources et la même règle.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from bid_assistant.analysis.text import fold
from bid_assistant.schemas.common import SourceReference
from bid_assistant.schemas.generated_documents import GeneratedSection

MARKER = "[À COMPLÉTER : {}]"
METHOD = "assemblage-v1"
SIZE_LABELS = {"micro": "micro-entreprise", "pme": "PME", "eti": "ETI", "ge": "grande entreprise"}

# Mots du titre d'une partie -> données qui l'alimentent (plan imposé : titres libres)
_FEEDS: tuple[tuple[str, str], ...] = (
    ("besoin|comprehension|contexte|enjeu|objet|attentes", "tender"),
    ("presentation|entreprise|societe|candidat|qui sommes", "company"),
    ("methodolog|demarche|methode|mise en oeuvre|deroulement|approche|prestation", "services"),
    (
        "equipe|moyens humains|personnel|intervenant|profil|ressources humaines|gouvernance",
        "capacity",
    ),
    ("moyens techniques|moyens materiels|outil|equipement|materiel|logiciel", "technical_means"),
    ("planning|calendrier|delai|phasage|jalon", "tender"),
    ("qualite|certification|norme", "certifications"),
    ("reference|experience|similaire|realisation", "references"),
)


@dataclass
class Facts:
    """Données vérifiées disponibles pour la rédaction."""

    company: dict[str, Any]
    services: list[dict[str, Any]] = field(default_factory=list)
    references: list[dict[str, Any]] = field(default_factory=list)
    certifications: list[dict[str, Any]] = field(default_factory=list)
    tender: dict[str, Any] = field(default_factory=dict)


def infer_feeds(title: str) -> tuple[str, ...]:
    import re

    folded = fold(title)
    return tuple(dict.fromkeys(feed for words, feed in _FEEDS if re.search(words, folded)))


def _src(document_id: str, name: str, excerpt: str | None = None) -> SourceReference:
    return SourceReference(
        document_id=document_id, document_name=name, excerpt=(excerpt or None) and excerpt[:2000]
    )


def _tender(f: Facts, title: str, lines: list[str], sources: list, missing: list) -> None:
    t = f.tender
    if not t:
        return
    folded = fold(title)
    if any(w in folded for w in ("planning", "calendrier", "delai", "phasage", "jalon")):
        if t.get("deadline_at"):
            lines.append(f"Date limite de remise des offres (avis officiel) : {t['deadline_at']}.")
            sources.append(_src(f"tender:{t['uid']}", "Avis officiel", t.get("deadline_at")))
        lines.append(MARKER.format("planning détaillé : jalons, durées, dépendances"))
        missing.append("planning détaillé")
        return
    text = (t.get("description") or t.get("title") or "").strip()
    lines.append(
        f"Objet de la consultation, tel que publié par {t.get('buyer') or "l'acheteur"} "
        f"(avis {t.get('source_id')}) : « {text[:700]}{'…' if len(text) > 700 else ''} »"
    )
    sources.append(_src(f"tender:{t['uid']}", "Avis officiel", text[:500]))
    lines.append(MARKER.format("votre analyse des enjeux et des attentes de l'acheteur"))
    missing.append("analyse des enjeux")


def _company(f: Facts, lines: list[str], sources: list, missing: list) -> None:
    c = f.company
    identity = [c["name"]]
    if c.get("size_band"):
        identity.append(SIZE_LABELS.get(c["size_band"], c["size_band"]))
    if c.get("siret") or c.get("siren"):
        identity.append(f"SIRET {c['siret']}" if c.get("siret") else f"SIREN {c['siren']}")
    lines.append(", ".join(identity) + ".")
    if c.get("description"):
        lines.append(c["description"])
    else:
        lines.append(MARKER.format("présentation de l'entreprise (activité, histoire, valeurs)"))
        missing.append("présentation de l'entreprise")
    if c.get("headcount"):
        lines.append(f"Effectif : {c['headcount']} personnes.")
    if c.get("sectors"):
        lines.append("Domaines d'activité : " + ", ".join(c["sectors"]) + ".")
    if c.get("hq_city"):
        lines.append(f"Siège : {c['hq_city']}.")
    awards = [r for r in f.references if r.get("origin") == "boamp_award"]
    if awards:
        lines.append(f"{len(awards)} marchés publics remportés (avis d'attribution BOAMP).")
    sources.append(_src("profile:company", "Profil de l'entreprise (validé)"))


def _services(f: Facts, lines: list[str], sources: list, missing: list) -> None:
    if not f.services:
        lines.append(MARKER.format("démarche proposée, étapes et livrables"))
        missing.append("méthodologie")
        return
    for s in f.services:
        line = f"• {s['name']}"
        if s.get("description"):
            line += f" : {s['description']}"
        extras = []
        if s.get("deliverables"):
            extras.append("livrables : " + ", ".join(s["deliverables"]))
        if s.get("technologies"):
            extras.append("technologies : " + ", ".join(s["technologies"]))
        lines.append(line + (f" ({' ; '.join(extras)})" if extras else ""))
        sources.append(_src(f"service:{s['id']}", f"Prestation déclarée : {s['name']}"))
    lines.append(MARKER.format("adaptation de la démarche au besoin de ce marché"))
    missing.append("adaptation au besoin")


def _capacity(f: Facts, lines: list[str], sources: list, missing: list) -> None:
    c = f.company
    known = False
    if c.get("headcount"):
        lines.append(f"Effectif de l'entreprise : {c['headcount']} personnes.")
        known = True
    if c.get("available_from"):
        lines.append(f"Disponibilité à partir du {c['available_from']}.")
        known = True
    if known:
        sources.append(_src("profile:capacity", "Profil : capacité"))
    lines.append(MARKER.format("équipe affectée au marché, rôles et CV des intervenants"))
    missing.append("équipe affectée")


def _technical(f: Facts, lines: list[str], sources: list, missing: list) -> None:
    means = f.company.get("technical_means")
    if means:
        lines.append(means)
        sources.append(_src("profile:technical_means", "Profil : moyens techniques"))
    else:
        lines.append(MARKER.format("moyens techniques et matériels mobilisés"))
        missing.append("moyens techniques")


def _certifications(f: Facts, lines: list[str], sources: list, missing: list) -> None:
    today = date.today().isoformat()
    valid = [c for c in f.certifications if not c.get("expires_on") or c["expires_on"] >= today]
    if not valid:
        lines.append(MARKER.format("démarche qualité, certifications en cours de validité"))
        missing.append("démarche qualité")
        return
    for c in valid:
        until = f" (valable jusqu'au {c['expires_on']})" if c.get("expires_on") else ""
        lines.append(f"• {c['name']}{until}")
        sources.append(_src(f"certification:{c['id']}", f"Certification : {c['name']}"))
    lines.append(MARKER.format("contrôles et indicateurs de suivi propres à ce marché"))
    missing.append("suivi qualité")


def _references(f: Facts, lines: list[str], sources: list, missing: list) -> None:
    refs = [r for r in f.references if r.get("validated") or r.get("origin") == "boamp_award"]
    if not refs:
        lines.append(MARKER.format("références de marchés similaires (client, date, objet)"))
        missing.append("références")
        return
    for r in refs[:10]:
        when = f", {r['awarded_on']}" if r.get("awarded_on") else ""
        lines.append(f"• {r['title']} : {r.get('buyer_name') or 'client non renseigné'}{when}.")
        label = "Avis d'attribution BOAMP" if r.get("origin") == "boamp_award" else "Référence"
        sources.append(_src(f"reference:{r['id']}", label, r.get("source_url")))
    if len(refs) > 10:
        lines.append(f"(et {len(refs) - 10} autres références vérifiables)")
    lines.append(MARKER.format("choisir les références les plus proches de ce marché"))
    missing.append("sélection des références")


_WRITERS = {
    "company": _company,
    "services": _services,
    "capacity": _capacity,
    "technical_means": _technical,
    "certifications": _certifications,
    "references": _references,
}


def generate(section_id: str, title: str, feeds: tuple[str, ...], facts: Facts) -> GeneratedSection:
    lines: list[str] = []
    sources: list[SourceReference] = []
    missing: list[str] = []
    for feed in feeds or infer_feeds(title):
        if feed == "tender":
            _tender(facts, title, lines, sources, missing)
        elif feed in _WRITERS:
            _WRITERS[feed](facts, lines, sources, missing)
    if not lines:
        lines.append(MARKER.format(f"contenu de la partie « {title} »"))
        missing.append(title)
    content = "\n".join(lines)
    # Sans source vérifiable, la section n'est qu'un champ à compléter (règle du schéma)
    if not sources:
        content = "\n".join(line for line in lines if line.startswith("[À COMPLÉTER"))
    return GeneratedSection(
        section_id=section_id,
        title=title,
        content=content,
        sources=sources,
        missing_fields=missing,
        model_id=METHOD,
    )
