"""Bibliothèque versionnée des trames TenderGraph (mode 3, §9.12.1).

Utilisée seulement quand le marché n'impose ni fichier ni plan. Chaque section
indique quelles données vérifiées l'alimentent (`feeds`) ; le générateur
n'écrit rien d'autre que ces données et des champs « À COMPLÉTER ».
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TemplateSection:
    id: str
    title: str
    guidance: str  # ce que l'acheteur attend en général dans cette partie
    feeds: tuple[str, ...]  # données de l'entreprise ou du marché utilisées


@dataclass(frozen=True)
class Template:
    code: str
    version: str
    title: str
    applies_to: str  # pièce attendue (ex. memoire_technique)
    description: str
    sections: tuple[TemplateSection, ...]

    @property
    def ref(self) -> str:
        return f"{self.code}@{self.version}"


_COMMON_START = (
    TemplateSection(
        "besoin",
        "Compréhension du besoin",
        "Reformuler l'objet, le contexte et les enjeux de l'acheteur, avec vos mots.",
        ("tender",),
    ),
    TemplateSection(
        "presentation",
        "Présentation de l'entreprise",
        "Identité, activité, taille, implantation.",
        ("company",),
    ),
)
_COMMON_END = (
    TemplateSection(
        "qualite",
        "Démarche qualité",
        "Certifications, contrôles, indicateurs de suivi.",
        ("certifications",),
    ),
    TemplateSection(
        "references",
        "Références",
        "Marchés similaires réalisés, vérifiables.",
        ("references",),
    ),
)

TEMPLATES: dict[str, Template] = {
    t.code: t
    for t in (
        Template(
            code="memoire-prestations-intellectuelles",
            version="1.0",
            title="Mémoire technique : prestations de services et intellectuelles",
            applies_to="memoire_technique",
            description="Études, informatique, conseil, assistance, maintenance applicative.",
            sections=(
                *_COMMON_START,
                TemplateSection(
                    "methodologie",
                    "Méthodologie proposée",
                    "Démarche, étapes, livrables, outils.",
                    ("services",),
                ),
                TemplateSection(
                    "equipe",
                    "Organisation et équipe projet",
                    "Rôles, profils, gouvernance, interlocuteurs.",
                    ("capacity",),
                ),
                TemplateSection(
                    "moyens",
                    "Moyens techniques",
                    "Outils, environnements, hébergement, sécurité.",
                    ("technical_means",),
                ),
                TemplateSection(
                    "planning",
                    "Planning prévisionnel",
                    "Jalons, durées, dépendances.",
                    ("tender",),
                ),
                TemplateSection(
                    "risques",
                    "Gestion des risques",
                    "Risques identifiés et mesures.",
                    (),
                ),
                *_COMMON_END,
            ),
        ),
        Template(
            code="memoire-travaux",
            version="1.0",
            title="Mémoire technique : travaux",
            applies_to="memoire_technique",
            description="Bâtiment, génie civil, aménagement, réseaux.",
            sections=(
                *_COMMON_START,
                TemplateSection(
                    "organisation-chantier",
                    "Organisation du chantier",
                    "Installation, phasage, encadrement, sous-traitance.",
                    ("capacity",),
                ),
                TemplateSection(
                    "moyens",
                    "Moyens humains et matériels",
                    "Effectifs affectés, engins, matériels.",
                    ("capacity", "technical_means"),
                ),
                TemplateSection(
                    "methodes",
                    "Méthodes d'exécution",
                    "Modes opératoires par lot ou ouvrage.",
                    ("services",),
                ),
                TemplateSection(
                    "securite-environnement",
                    "Sécurité, hygiène et environnement",
                    "Prévention, gestion des déchets, nuisances.",
                    (),
                ),
                TemplateSection(
                    "planning", "Planning d'exécution", "Durées et enchaînements.", ("tender",)
                ),
                *_COMMON_END,
            ),
        ),
        Template(
            code="memoire-fournitures",
            version="1.0",
            title="Mémoire technique : fournitures",
            applies_to="memoire_technique",
            description="Équipements, matériels, consommables, avec livraison et service.",
            sections=(
                *_COMMON_START,
                TemplateSection(
                    "produits",
                    "Produits proposés",
                    "Caractéristiques, conformité aux spécifications, fiches techniques.",
                    ("services",),
                ),
                TemplateSection(
                    "logistique",
                    "Livraison et logistique",
                    "Délais, modalités, conditionnement.",
                    (),
                ),
                TemplateSection(
                    "sav",
                    "Garantie et service après-vente",
                    "Garanties, maintenance, pièces détachées.",
                    ("technical_means",),
                ),
                *_COMMON_END,
            ),
        ),
    )
}


def get(code: str) -> Template:
    if code not in TEMPLATES:
        raise KeyError(f"trame inconnue : {code}")
    return TEMPLATES[code]


def default_for(contract_types: list[str]) -> Template:
    """Trame proposée par défaut selon le type de marché (l'utilisateur choisit)."""
    types = {t.upper() for t in contract_types}
    if "TRAVAUX" in types:
        return TEMPLATES["memoire-travaux"]
    if "FOURNITURES" in types and "SERVICES" not in types:
        return TEMPLATES["memoire-fournitures"]
    return TEMPLATES["memoire-prestations-intellectuelles"]
