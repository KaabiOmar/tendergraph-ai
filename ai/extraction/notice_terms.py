"""Conditions de participation et critères d'attribution lus dans l'avis lui-même.

Avant cette extraction, le prototype affichait pour chaque avis « critères
d'éligibilité : non extraits, consulter le règlement ». Les avis BOAMP contiennent
pourtant ces informations, structurées :
- **eForms** : critères d'attribution avec leur type (prix, qualité, coût) et leur
  pondération exacte, critères de sélection (aptitude, capacité économique,
  capacité technique), durée, variantes, marché réservé, garanties, lots ;
- **FNSimple** : critères d'attribution en texte (« Prix pondéré à 60 % »),
  capacités exigées, durée, variantes, marché réservé, visite, lots ;
- **MAPA** : critères pondérés, liste des justificatifs demandés, garanties, durée.

Règles :
- rien n'est inventé : un élément absent de l'avis reste `None` (affiché « non
  précisé dans l'avis ») ; les textes sont repris tels quels, nettoyés des e-mails
  et téléphones, tronqués ;
- les pièces demandées sont reconnues avec le même vocabulaire que le Bid
  Assistant (`bid_assistant.analysis.requirement_extractor.PIECES`) ;
- l'avis résume le règlement de consultation sans le remplacer : l'interface le dit.
"""

from __future__ import annotations

import json
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from bid_assistant.analysis.requirement_extractor import PIECES
from bid_assistant.analysis.text import fold
from ingestion.common.pii import scrub_text

METHOD = "notice-terms-v1"
MAX_TEXT = 1200


class AwardCriterion(BaseModel):
    model_config = ConfigDict(frozen=True)
    label: str
    kind: Literal["price", "quality", "cost", "other"]
    weight: float | None = None
    unit: Literal["%", "points"] | None = None


class SelectionRequirement(BaseModel):
    model_config = ConfigDict(frozen=True)
    kind: Literal["suitability", "economic", "technical", "other"]
    text: str


class NoticeTerms(BaseModel):
    """Ce que l'avis dit des conditions de participation et du jugement des offres."""

    model_config = ConfigDict(extra="forbid")
    method: str = METHOD
    source_format: str
    award_criteria: list[AwardCriterion] = Field(default_factory=list)
    award_basis: str | None = None  # ex. « critères énoncés dans les documents de la consultation »
    criteria_vary_by_lot: bool = False
    selection: list[SelectionRequirement] = Field(default_factory=list)
    documents: list[str] = Field(default_factory=list)  # libellés des pièces demandées
    duration_months: float | None = None
    variants_allowed: bool | None = None
    reserved: bool | None = None
    site_visit: Literal["mandatory", "optional"] | None = None
    guarantees: str | None = None
    lots: int | None = None

    def is_empty(self) -> bool:
        return not any(
            (self.award_criteria, self.award_basis, self.selection, self.documents,
             self.duration_months, self.variants_allowed is not None, self.reserved is not None,
             self.site_visit, self.guarantees, self.lots)
        )  # fmt: skip


# --- outils -------------------------------------------------------------------------


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else [] if value is None else [value]


def _text(value: Any) -> str | None:
    if isinstance(value, dict):
        value = value.get("#text")
    if isinstance(value, list):
        value = " ".join(t for t in (_text(v) for v in value) if t)
    if value in (None, ""):
        return None
    text = re.sub(r"\s+", " ", scrub_text(str(value))).strip()
    return text[:MAX_TEXT] or None


def _raw_text(value: Any) -> str | None:
    """Texte avec ses retours à la ligne (utile pour lire une liste de critères)."""
    if isinstance(value, dict):
        value = value.get("#text")
    if not isinstance(value, str) or not value.strip():
        return None
    return scrub_text(value)[: MAX_TEXT * 2]


def _get(node: Any, *path: str) -> Any:
    for key in path:
        if isinstance(node, list):
            node = node[0] if node else None
        if not isinstance(node, dict):
            return None
        node = node.get(key)
    return node


def _all(node: Any, *path: str) -> list[Any]:
    """Tous les nœuds au bout de `path`, en traversant les listes."""
    if not path:
        return _list(node)
    out = []
    for item in _list(node):
        if isinstance(item, dict) and path[0] in item:
            out += _all(item[path[0]], *path[1:])
    return out


def _yes_no(node: Any) -> bool | None:
    """`{"oui": ...}` / `{"non": ...}` (FNSimple, MAPA) -> bool."""
    if isinstance(node, dict):
        if "oui" in node:
            return True
        if "non" in node:
            return False
    return None


def _number(value: Any) -> float | None:
    try:
        return float(str(_text(value) or "").replace(",", "."))
    except ValueError:
        return None


def documents_in(texts: list[str]) -> list[str]:
    """Pièces demandées reconnues dans des textes (vocabulaire du Bid Assistant)."""
    folded = " ".join(fold(t) for t in texts)
    return [p.label for p in PIECES if re.search(p.pattern, folded)]


_WEIGHTED = re.compile(
    r"(?P<name>[A-Za-zÀ-ÿ'’ ()\-/,]{3,120}?)\s*(?:[:=\-–(]|pond[ée]r[ée]e?s?\s+(?:à|a)|sur)?\s*"
    r"(?P<w>\d{1,3}(?:[.,]\d+)?)\s*(?P<u>%|points?|pts)",
    re.IGNORECASE,
)
_NOISE = re.compile(
    r"^(?:\d+[.)]?\s*|[-•*]\s*)*(?:(?:le|la|les)\s+)?(?:crit[eè]re\s*(?:n°\s*\d+)?\s*:?\s*)?",
    re.IGNORECASE,
)
_TAIL = re.compile(r"\s*(?:pond[ée]r[ée]e?s?\s*(?:à|a)?|\(|:|-|–|sur)\s*$", re.IGNORECASE)


def _kind(label: str) -> Literal["price", "quality", "cost", "other"]:
    folded = fold(label)
    if re.search(r"\bprix\b|\btarif|montant de l'offre|offre financiere", folded):
        return "price"
    if re.search(r"\bcout\b|cout global|cycle de vie", folded):
        return "cost"
    if re.search(r"technique|qualit|methodolog|valeur|delai|environnement|social|developpement durable|"
                 r"moyens|organisation|performance|memoire|references|experience", folded):  # fmt: skip
        return "quality"
    return "other"


_STARTS_WITH_WEIGHT = re.compile(
    r"^\s*(?:\d+[.)]\s+)?\d{1,3}(?:[.,]\d+)?\s*(?:%|(?:points?|pts)\b)", re.IGNORECASE
)
# « 60,00 %  La valeur technique  30,00 %  Le prix » : poids puis libellé, plusieurs par ligne
_WEIGHT_FIRST = re.compile(
    r"(?P<w>\d{1,3}(?:[.,]\d+)?)\s*(?P<u>%|points?|pts)\s*[:\-–\t ]\s*"
    r"(?P<name>[^%\n]{3,200}?)(?=\s+\d{1,3}(?:[.,]\d+)?\s*(?:%|points?|pts)|\s*$)",
    re.IGNORECASE,
)
_UNITLESS = re.compile(
    r"(?P<name>[A-Za-zÀ-ÿ'’ ()/,]{3,120}?)\s*[:\-–=]\s*(?P<w>\d{1,3}(?:[.,]\d+)?)(?![\d.,]*\s*(?:%|points?|pts|€|euros?|jours?|mois|ans?))"
)


def _criterion(label: str, weight: float, unit: str) -> AwardCriterion | None:
    label = _TAIL.sub("", _NOISE.sub("", label.strip())).strip(" .,:-–(\t")
    if len(label) < 3 or not re.search(r"[A-Za-zÀ-ÿ]{3}", label):
        return None
    if unit == "%" and weight > 100:
        return None
    return AwardCriterion(label=label[:200], kind=_kind(label), weight=weight, unit=unit)  # type: ignore[arg-type]


_CONNECTOR = re.compile(
    r"^(?:du|de|des|d['’]|soit|et|ou|à|a|au|aux|en|par|sur|dont|pour|avec|selon|dans|sous|"
    r"note|notes?)\b",
    re.IGNORECASE,
)


def _plausible(label: str) -> bool:
    """Un libellé lu dans du texte doit commencer par un mot, pas par un fragment de
    phrase (« du mémoire… », « soit 60 % de la note… », « ) valeur… »)."""
    return bool(re.match(r"[A-Za-zÀ-ÿ]", label)) and not _CONNECTOR.match(label)


def _consistent(criteria: list[AwardCriterion]) -> bool:
    """Lu dans du texte libre, un jeu de pondérations n'est gardé que s'il est cohérent :
    tout en %, total de 100 (à 0,5 près), libellés plausibles et distincts. Sinon le
    texte de l'avis est montré tel quel."""
    weights = [c.weight for c in criteria if c.unit == "%"]
    labels = [c.label.casefold() for c in criteria]
    return (
        len(weights) == len(criteria)
        and abs(sum(weights) - 100) <= 0.5
        and all(_plausible(c.label) for c in criteria)
        and len(set(labels)) == len(labels)
    )


def weighted_criteria(text: str | None) -> list[AwardCriterion]:
    """Critères pondérés écrits en texte libre. Trois formes observées :
    « Prix pondéré à 65 % », « 60,00 %  La valeur technique », « Prix - 40 Valeur
    technique - 60 » (sans unité : retenu seulement si le total fait 100)."""
    out: list[AwardCriterion] = []
    for line in re.split(r"[\n;]", text or ""):
        if _STARTS_WITH_WEIGHT.match(line):
            for first in _WEIGHT_FIRST.finditer(line):
                unit = "%" if first.group("u") == "%" else "points"
                found = _criterion(
                    first.group("name"), float(first.group("w").replace(",", ".")), unit
                )
                out += [found] if found else []
            continue
        for part in re.split(r"(?<=%)\s*[.,]?\s+(?=\S)", line):
            for match in _WEIGHTED.finditer(part):
                unit = "%" if match.group("u") == "%" else "points"
                found = _criterion(
                    match.group("name"), float(match.group("w").replace(",", ".")), unit
                )
                out += [found] if found else []
    if out:
        return out if _consistent(out) else []
    if not text:
        return out
    loose = [
        (m.group("name"), float(m.group("w").replace(",", "."))) for m in _UNITLESS.finditer(text)
    ]
    if len(loose) >= 2 and 99 <= sum(w for _, w in loose) <= 101:
        out = [c for c in (_criterion(name, w, "%") for name, w in loose) if c]
    return out


# --- eForms --------------------------------------------------------------------------

_KIND_LABEL = {"price": "Prix", "quality": "Qualité", "cost": "Coût", "other": "Critère"}


def _structured_label(text: str | None, kind: str) -> str:
    """Libellé saisi par l'acheteur dans un champ structuré : numérotation de tête
    retirée (« 2-Organisation », « 1.Prix ») ; s'il ne reste aucun mot (« 60 »,
    « 47/60 »), le critère est nommé par son type, dont la pondération est fiable."""
    cleaned = re.sub(r"^[\s\d.\-–•)(:/]+", "", text or "").strip()
    return (
        cleaned[:200] if re.search(r"[A-Za-zÀ-ÿ]{3}", cleaned) else _KIND_LABEL.get(kind, "Critère")
    )


_SELECTION_KIND = (
    (("slc-suit", "sui-"), "suitability"),
    (("slc-stand", "ef-stand"), "economic"),
    (("slc-abil", "tp-abil"), "technical"),
)
_DURATION = {"MONTH": 1.0, "YEAR": 12.0, "DAY": 1 / 30.4375, "WEEK": 7 / 30.4375}


def _selection_kind(code: str) -> Literal["suitability", "economic", "technical", "other"]:
    for prefixes, kind in _SELECTION_KIND:
        if code.startswith(prefixes):
            return kind  # type: ignore[return-value]
    return "other"


def _eforms_award(terms: Any) -> list[AwardCriterion]:
    out = []
    for criterion in _all(
        terms, "cac:AwardingTerms", "cac:AwardingCriterion", "cac:SubordinateAwardingCriterion"
    ):
        kind = _text(_get(criterion, "cbc:AwardingCriterionTypeCode")) or "other"
        # Nom court (« Prix ») d'abord ; la description est souvent longue ou générique
        label = _structured_label(
            _text(_get(criterion, "cbc:Name")) or _text(_get(criterion, "cbc:Description")), kind
        )
        weight, unit = None, None
        for param in _all(criterion, "ext:UBLExtensions", "ext:UBLExtension", "ext:ExtensionContent",
                          "efext:EformsExtension", "efac:AwardCriterionParameter"):  # fmt: skip
            code = _text(_get(param, "efbc:ParameterCode")) or ""
            value = _number(_get(param, "efbc:ParameterNumeric"))
            if value is not None and code.startswith(("per-", "poi-")):
                weight, unit = value, "%" if code.startswith("per-") else "points"
        out.append(
            AwardCriterion(
                label=label[:200],
                kind=kind if kind in ("price", "quality", "cost") else "other",  # type: ignore[arg-type]
                weight=weight,
                unit=unit,
            )
        )
    if any(c.weight is not None for c in out):
        return out
    # Pondération écrite en texte libre au lieu de sous-critères structurés
    for criterion in _all(terms, "cac:AwardingTerms", "cac:AwardingCriterion"):
        for key in ("cbc:CalculationExpression", "cbc:Description"):
            parsed = weighted_criteria(_raw_text(_get(criterion, key)))
            if parsed:
                return parsed
    return out


def _eforms(notice: dict[str, Any]) -> NoticeTerms:
    lots = _list(notice.get("cac:ProcurementProjectLot"))
    terms = NoticeTerms(source_format="EFORMS", lots=len(lots) or None)
    per_lot = [_eforms_award(_get(lot, "cac:TenderingTerms")) for lot in lots]
    with_criteria = [c for c in per_lot if c]
    if not with_criteria:
        for lot in lots:
            for criterion in _all(
                _get(lot, "cac:TenderingTerms"), "cac:AwardingTerms", "cac:AwardingCriterion"
            ):
                basis = _text(_get(criterion, "cbc:CalculationExpression")) or _text(
                    _get(criterion, "cbc:Description")
                )
                if basis and terms.award_basis is None:
                    terms.award_basis = basis
    if with_criteria:
        terms.award_criteria = with_criteria[0]
        terms.criteria_vary_by_lot = any(
            {(c.label.casefold(), c.weight) for c in other}
            != {(c.label.casefold(), c.weight) for c in with_criteria[0]}
            for other in with_criteria[1:]
        )
    scopes = [notice.get("cac:TenderingTerms"), *(_get(lot, "cac:TenderingTerms") for lot in lots)]
    seen: set[tuple[str, str]] = set()
    for scope in scopes:
        for criterion in _all(scope, "ext:UBLExtensions", "ext:UBLExtension", "ext:ExtensionContent",
                              "efext:EformsExtension", "efac:SelectionCriteria"):  # fmt: skip
            text = _text(_get(criterion, "cbc:Description"))
            code = _text(_get(criterion, "cbc:TendererRequirementTypeCode")) or ""
            if text and (code, text) not in seen:
                seen.add((code, text))
                terms.selection.append(SelectionRequirement(kind=_selection_kind(code), text=text))
    for lot in lots:
        tendering = _get(lot, "cac:TenderingTerms")
        if terms.duration_months is None:
            measure = _get(
                lot, "cac:ProcurementProject", "cac:PlannedPeriod", "cbc:DurationMeasure"
            )
            unit = measure.get("@unitCode") if isinstance(measure, dict) else None
            value = _number(measure)
            if value and unit in _DURATION:
                terms.duration_months = round(value * _DURATION[unit], 1)
        variant = _text(_get(tendering, "cbc:VariantConstraintCode"))
        if variant and terms.variants_allowed is None:
            terms.variants_allowed = variant in ("allowed", "required")
        for requirement in _all(
            tendering, "cac:TendererQualificationRequest", "cac:SpecificTendererRequirement"
        ):
            code_node = _get(requirement, "cbc:TendererRequirementTypeCode")
            if isinstance(code_node, dict) and code_node.get("@listName") == "reserved-procurement":
                reserved = (_text(code_node) or "none") != "none"
                terms.reserved = bool(terms.reserved) or reserved
        guarantee = _get(tendering, "cac:RequiredFinancialGuarantee")
        if (
            guarantee
            and terms.guarantees is None
            and _text(_get(guarantee, "cbc:GuaranteeTypeCode")) == "true"
        ):
            terms.guarantees = (
                _text(_get(guarantee, "cbc:Description")) or "Garantie exigée (voir le règlement)"
            )
    terms.documents = documents_in([s.text for s in terms.selection])
    return terms


# --- FNSimple et MAPA ----------------------------------------------------------------


def _fnsimple(section: dict[str, Any]) -> NoticeTerms:
    procedure = section.get("procedure") or {}
    nature = section.get("natureMarche") or {}
    lots = _all(section, "lots", "lot")
    terms = NoticeTerms(source_format="FNSimple", lots=len(lots) or None)
    basis = _text(procedure.get("criteresAttrib"))
    terms.award_criteria = weighted_criteria(_raw_text(procedure.get("criteresAttrib")))
    if basis and not terms.award_criteria:
        terms.award_basis = basis
    for key, kind in (("capaciteExercice", "suitability"), ("capaciteEcoFin", "economic"),
                      ("capaciteTech", "technical")):  # fmt: skip
        text = _text(procedure.get(key))
        if text:
            terms.selection.append(SelectionRequirement(kind=kind, text=text))  # type: ignore[arg-type]
    terms.duration_months = _number(nature.get("dureeMois"))
    terms.variants_allowed = _yes_no(procedure.get("variantes"))
    terms.reserved = _yes_no(nature.get("reservationMarche"))
    visit = _text(_get(section, "informComplementaire", "oui", "visiteDetail"))
    if visit:
        terms.site_visit = "mandatory" if "obligatoire" in fold(visit) else "optional"
    terms.documents = documents_in([s.text for s in terms.selection])
    return terms


# Justificatifs MAPA (clés de `justifications`) -> pièce du Bid Assistant
_MAPA_JUSTIFICATIONS = {
    "DC1": "dc1", "DC2": "dc2", "DC4": "dc4", "chiffresAffaires": "chiffre_affaires",
    "effectifs": "effectifs", "attestationObligationsFiscales": "attestation_fiscale",
    "listeTravaux": "references", "listeFournituresServices": "references",
    "risquesProfessionels": "assurance", "bilans": "chiffre_affaires",
}  # fmt: skip


def _mapa(section: dict[str, Any]) -> NoticeTerms:
    lots = _all(section, "lots", "lot")
    terms = NoticeTerms(source_format="MAPA", lots=len(lots) or None)
    criteria = section.get("criteres") or {}
    for weighted in _list(criteria.get("criterePondere")):
        label = _text(_get(weighted, "critere"))
        weight = _number(_get(weighted, "criterePCT"))
        if label:
            terms.award_criteria.append(
                AwardCriterion(
                    label=label[:200],
                    kind=_kind(label),
                    weight=weight,
                    unit="%" if weight is not None else None,
                )
            )
    if terms.award_criteria and not _consistent(terms.award_criteria):
        # Sous-critères listés avec les critères : garder le premier niveau s'il fait 100
        top = [c for c in terms.award_criteria if not fold(c.label).startswith("sous-critere")]
        if _consistent(top):
            terms.award_criteria = top
    if not terms.award_criteria and isinstance(criteria, dict):
        if "critereCDC" in criteria:
            terms.award_basis = (
                "Critères énoncés dans le cahier des charges (règlement de consultation)"
            )
        elif "criterePrix" in criteria:
            terms.award_criteria = [
                AwardCriterion(label="Prix", kind="price", weight=100.0, unit="%")
            ]
    justifications = section.get("justifications") or {}
    labels = {p.key: p.label for p in PIECES}
    keys = [_MAPA_JUSTIFICATIONS[k] for k in justifications if k in _MAPA_JUSTIFICATIONS]
    terms.documents = list(dict.fromkeys(labels[k] for k in keys))
    other = _text(justifications.get("justificationAutre"))
    if other:
        terms.selection.append(SelectionRequirement(kind="other", text=other))
        terms.documents = list(dict.fromkeys([*terms.documents, *documents_in([other])]))
    terms.duration_months = _number(_get(section, "duree", "nbMois"))
    terms.variants_allowed = _yes_no(_get(section, "caracteristiques", "variantes"))
    terms.guarantees = _text(_get(section, "conditions", "garanties"))
    return terms


def extract_boamp(raw_donnees: Any) -> NoticeTerms | None:
    """Termes de l'avis BOAMP (champ `donnees`) ; None si rien d'exploitable.

    Une structure inattendue donne None (les termes manquent) au lieu d'une exception :
    les termes sont un complément, ils ne doivent jamais faire rejeter un avis."""
    try:
        return _extract_boamp(raw_donnees)
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


def _extract_boamp(raw_donnees: Any) -> NoticeTerms | None:
    try:
        data = json.loads(raw_donnees) if isinstance(raw_donnees, str) else raw_donnees
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict) or not data:
        return None
    fmt = next(iter(data))
    body = data[fmt]
    if not isinstance(body, dict):
        return None
    if fmt == "EFORMS":
        notice = next(iter(body.values()), None)
        terms = _eforms(notice) if isinstance(notice, dict) else None
    elif fmt == "FNSimple":
        terms = _fnsimple(body["initial"]) if isinstance(body.get("initial"), dict) else None
    elif fmt == "MAPA":
        terms = _mapa(body["initial"]) if isinstance(body.get("initial"), dict) else None
    else:
        terms = None
    return None if terms is None or terms.is_empty() else terms


# --- TED (champs de la Search API, listes à plat sur tous les lots) ------------------


def _localized(value: Any) -> list[str]:
    if isinstance(value, dict):
        lang = next((k for k in ("fra", "eng") if value.get(k)), next(iter(value), None))
        value = value.get(lang) if lang else None
    return [str(v) for v in _list(value) if v not in (None, "")]


def _ted_award(record: dict[str, Any]) -> tuple[list[AwardCriterion], bool]:
    """Les listes `award-criterion-*-lot` mettent bout à bout les critères de tous les
    lots : un lot se termine quand ses pondérations (en % ou en points) atteignent 100,
    ou quand un libellé déjà vu revient alors que le total dépasserait 100. Un libellé qui n'est qu'un nombre
    (pondération saisie à la place du nom) rend le tout illisible : rien n'est montré."""
    numbers = _list(record.get("award-criterion-number-lot"))
    # Nom court s'il existe (« Prix »), sinon la description (parfois un paragraphe)
    names = _localized(record.get("award-criterion-name-lot"))
    labels = (
        names
        if len(names) == len(numbers)
        else _localized(record.get("award-criterion-description-lot"))
    )
    kinds = _list(record.get("award-criterion-type-lot"))
    codes = _list(record.get("award-criterion-number-weight-lot"))
    if not labels or not (len(labels) == len(numbers) == len(kinds) == len(codes)):
        return [], False
    if any(re.fullmatch(r"[\d\s.,%]+", str(_text(label) or "")) for label in labels):
        return [], False
    cleaned = [
        _structured_label(_text(label), str(kind))
        for label, kind in zip(labels, kinds, strict=True)
    ]
    if len(cleaned) > 1 and len({c.casefold() for c in cleaned}) == 1:
        # Même texte pour chaque critère (« voir le règlement ») : nommés par leur type
        cleaned = [_KIND_LABEL.get(str(kind), "Critère") for kind in kinds]
    groups: list[list[AwardCriterion]] = [[]]
    total = 0.0
    for name, number, kind, code in zip(cleaned, numbers, kinds, codes, strict=True):
        weight = _number(number)
        unit = (
            "%"
            if str(code).startswith("per-")
            else "points"
            if str(code).startswith("poi-")
            else None
        )
        repeated = any(c.label.casefold() == name.casefold() for c in groups[-1])
        restart = bool(groups[-1]) and groups[-1][0].label.casefold() == name.casefold()
        # Le total qui atteint 100 ferme un lot. Un libellé répété ouvre un nouveau lot
        # si la liste recommence (retour du premier critère) ou si le total dépasserait
        # 100 ; sinon ce sont deux sous-critères du même nom.
        if repeated and (restart or unit is None or total + (weight or 0) > 100.5):
            groups.append([])
            total = 0.0
        groups[-1].append(
            AwardCriterion(
                label=name,
                kind=kind if kind in ("price", "quality", "cost") else "other",
                weight=weight if unit else None,
                unit=unit,  # type: ignore[arg-type]
            )
        )
        total += weight if unit and weight else 0
        if unit and abs(total - 100) <= 0.5:
            groups.append([])
            total = 0.0
    groups = [g for g in groups if g]
    if not groups:
        return [], False
    head = groups[0]
    names = [c.label.casefold() for c in head]
    percents = [c.weight for c in head if c.unit == "%"]
    # Lot retenu incohérent (libellés génériques répétés, total en % différent de 100) :
    # mieux vaut ne rien montrer que des pondérations fausses
    generic = len(names) > 1 and len(set(names)) == 1
    distinct_overall = {c.label.casefold() for g in groups for c in g}
    truncated = len(head) == 1 and len(distinct_overall) > 1  # lot coupé trop tôt
    if generic or truncated or (percents and abs(sum(percents) - 100) > 0.5):
        return [], False
    first = {(c.label.casefold(), c.weight) for c in head}
    return groups[0], any({(c.label.casefold(), c.weight) for c in g} != first for g in groups[1:])


def extract_ted(record: dict[str, Any]) -> NoticeTerms | None:
    """Termes d'un avis TED ; None si rien d'exploitable ou structure inattendue."""
    try:
        return _extract_ted(record)
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


def _extract_ted(record: dict[str, Any]) -> NoticeTerms | None:
    lots = _list(record.get("duration-period-value-lot")) or _list(
        record.get("reserved-procurement-lot")
    )
    terms = NoticeTerms(source_format="TED", lots=len(lots) or None)
    terms.award_criteria, terms.criteria_vary_by_lot = _ted_award(record)
    for text in _localized(record.get("selection-criterion-description-lot")):
        cleaned = _text(text)
        if cleaned and cleaned not in {s.text for s in terms.selection}:
            terms.selection.append(SelectionRequirement(kind="other", text=cleaned))
    values, units = (
        _list(record.get("duration-period-value-lot")),
        _list(record.get("duration-period-unit-lot")),
    )
    if values and units and units[0] in _DURATION and _number(values[0]):
        terms.duration_months = round(_number(values[0]) * _DURATION[units[0]], 1)  # type: ignore[operator]
    reserved = [str(r) for r in _list(record.get("reserved-procurement-lot")) if r]
    if reserved:
        terms.reserved = any(r != "none" for r in reserved)
    variant = _list(record.get("tender-variant"))
    if variant:
        terms.variants_allowed = any(
            str(v).lower() in ("true", "allowed", "required") for v in variant
        )
    if any(str(g).lower() == "true" for g in _list(record.get("guarantee-required-lot"))):
        description = next(iter(_localized(record.get("guarantee-required-description-lot"))), None)
        terms.guarantees = _text(description) or "Garantie exigée (voir le règlement)"
    terms.documents = documents_in([s.text for s in terms.selection])
    return None if terms.is_empty() else terms
