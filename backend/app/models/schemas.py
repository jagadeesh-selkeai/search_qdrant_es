from __future__ import annotations

from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


class SearchMode(str, Enum):
    auto = "auto"
    exact = "exact"
    fuzzy = "fuzzy"


class QueryRequest(BaseModel):
    target_env: Literal["dev", "prod"] = Field(default="dev")
    mode: SearchMode = Field(default=SearchMode.auto)

    # If provided => filter to this logical "collection" (document_type in Qdrant, collection_name in ES).
    # If not provided => search across all logical collections.
    collection_name: Optional[str] = None

    # Most searches happen on title + doc number.
    # For fuzzy search requirements:
    # - title fuzzy uses doc_title/title field
    # - docid fuzzy uses document_number/docid field
    title: Optional[str] = None
    docid: Optional[str] = None

    # Convenience: if user sends a single `q`, we search both title + docid (best effort).
    q: Optional[str] = None

    # Date filtering
    year: Optional[int] = Field(default=None, ge=1900, le=3000)
    date_from: Optional[str] = None  # "YYYY-MM-DD"
    date_to: Optional[str] = None  # "YYYY-MM-DD"

    limit: int = Field(default=10, ge=1, le=100)

    # If true, backend will create an export file and return export metadata.
    export: bool = Field(default=False)


class SearchHit(BaseModel):
    docid: str
    title: str
    source: Literal["qdrant", "elastic"]
    score: Optional[float] = None


class QueryResponse(BaseModel):
    used_mode: Literal["exact", "fuzzy", "mixed"]
    target_env: Literal["dev", "prod"]
    applied_filters: dict[str, Any] = Field(default_factory=dict)
    results: list[SearchHit]
    export: Optional[dict[str, Any]] = None


class SlackSlashQueryResponse(BaseModel):
    response_type: Literal["ephemeral", "in_channel"] = "ephemeral"
    text: str

