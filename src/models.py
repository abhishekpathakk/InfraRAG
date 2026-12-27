"""Pydantic data models for InfraRAG."""

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class DocumentChunk(BaseModel):
    chunk_id: str
    source_file: str
    section_title: str = "General"
    content: str
    source: str = "internal"
    path: str = ""
    type: str = "internal"  # 'internal' or 'public'
    token_count: int = 0
    metadata: dict[str, Any] = Field(default_factory=dict)


class Citation(BaseModel):
    source_file: str
    section_title: str
    chunk_id: str
    relevance_score: float = 0.0
    source: str = "internal"
    path: str = ""
    type: str = "internal"

    @field_validator("path", mode="before")
    @classmethod
    def sanitize_path(cls, v: Any) -> str:
        if not v:
            return ""
        s = str(v)
        if "data/" in s:
            return "data/" + s.split("data/", 1)[1]
        return s


class RAGResponse(BaseModel):
    query: str
    answer: str
    citations: list[Citation] = Field(default_factory=list)
    # Closest passages on a refusal, best first. Pointers for the reader, never an answer.
    related: list[Citation] = Field(default_factory=list)
    confidence: Literal["high", "medium", "low"] = "high"  # "high": a model found the answer complete; "low": refused
    retrieved_chunks: list[DocumentChunk] = Field(default_factory=list)
    conflict: bool = False  # the quoted passages give different answers to the question
    chosen_by: Literal["search", "gemini"] = "search"  # what picked the passages, or refused
    searched_again_for: list[str] = Field(default_factory=list)  # the words of the second search, if there was one
    latency_ms: float = 0.0
    retrieval_latency_ms: float = 0.0
    generation_latency_ms: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0
