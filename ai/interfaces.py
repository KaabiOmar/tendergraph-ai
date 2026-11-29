"""Interfaces du moteur IA.

Chaque brique est un `Protocol` : on peut changer de modèle d'embeddings, de
reranker ou de fournisseur LLM (local, Amazon Bedrock...) sans toucher à la
logique métier. Les implémentations vivent dans les sous-paquets
(`ai/embeddings`, `ai/matching`, `ai/reranking`, `ai/rag`).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, TypeVar, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T", bound=BaseModel)


class Candidate(BaseModel):
    model_config = ConfigDict(frozen=True)

    item_id: str
    score: float
    method: str = Field(description="keyword | bm25 | dense | hybrid | rerank")


class RetrievalQuery(BaseModel):
    model_config = ConfigDict(frozen=True)

    text: str
    company_id: str | None = None
    filters: dict[str, str | int | float | bool | list[str]] = Field(default_factory=dict)


@runtime_checkable
class Embedder(Protocol):
    model_id: str
    dimension: int

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_queries(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


@runtime_checkable
class Retriever(Protocol):
    name: str

    def search(self, query: RetrievalQuery, k: int) -> list[Candidate]: ...


@runtime_checkable
class Reranker(Protocol):
    model_id: str

    def rerank(self, query: str, candidates: Sequence[Candidate], k: int) -> list[Candidate]: ...


class Prompt(BaseModel):
    """Les prompts sont versionnés (traçabilité MLflow et des générations)."""

    model_config = ConfigDict(frozen=True)

    prompt_id: str
    version: str
    system: str
    user: str


class LLMUsage(BaseModel):
    model_config = ConfigDict(frozen=True)

    model_id: str
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)


@runtime_checkable
class LLMClient(Protocol):
    """Fournisseur LLM interchangeable. Les sorties structurées sont validées par Pydantic ;
    une réponse invalide lève une erreur au lieu d'être utilisée."""

    model_id: str

    def generate_text(self, prompt: Prompt, *, max_tokens: int) -> tuple[str, LLMUsage]: ...

    def generate_structured(
        self, prompt: Prompt, schema: type[T], *, max_tokens: int
    ) -> tuple[T, LLMUsage]: ...


class MatchScore(BaseModel):
    """Score décomposé d'une recommandation.

    `administrative` vaut None tant que les critères d'éligibilité n'ont pas été
    extraits avec une source : l'interface affiche alors « À vérifier ».
    Aucun champ ne représente une probabilité de gain.
    """

    model_config = ConfigDict(frozen=True)

    skills: float = Field(ge=0.0, le=1.0)
    geography: float | None = Field(default=None, ge=0.0, le=1.0)
    deadline_feasibility: float | None = Field(default=None, ge=0.0, le=1.0)
    administrative: float | None = Field(default=None, ge=0.0, le=1.0)
    overall: float = Field(ge=0.0, le=1.0)
