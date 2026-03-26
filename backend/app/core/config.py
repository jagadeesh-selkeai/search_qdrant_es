from __future__ import annotations

from pathlib import Path
from typing import Literal, Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


WorkspaceRoot = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """
    Loads both dev + prod connectivity from .env so the same service can query either.
    """

    model_config = SettingsConfigDict(
        env_file=str(WorkspaceRoot / ".env"),
        extra="ignore",
    )

    # Service auth (for /apis/*). If unset, auth is disabled (dev convenience).
    APIS_API_KEY: Optional[str] = Field(default=None)

    # Slack
    SLACK_WEBHOOK_URL: Optional[str] = Field(default=None)
    SLACK_SIGNING_SECRET: Optional[str] = Field(default=None)

    # Elastic
    ES_INDEX: str = Field(default="*")

    # Qdrant
    QDRANT_COLLECTIONS: Optional[str] = Field(
        default=None,
        description="Comma-separated Qdrant collection names to search. If unset, service will list all collections.",
    )

    # Defaults for search
    DEFAULT_LIMIT: int = Field(default=10, ge=1, le=100)
    MAX_LIMIT: int = Field(default=50, ge=1, le=200)

    # Which payload keys to use in Qdrant
    QDRANT_PAYLOAD_TITLE_FIELD: str = Field(default="document_title")
    QDRANT_PAYLOAD_DOCID_FIELD: str = Field(default="document_number")
    QDRANT_PAYLOAD_COLLECTION_FIELD: str = Field(default="document_type")
    QDRANT_PAYLOAD_DATE_FIELD: str = Field(default="date_of_issue")

    # Which ES field names to use (based on the mapping you provided)
    ES_FIELD_TITLE: str = Field(default="title")
    ES_FIELD_DOCID: str = Field(default="docid")
    ES_FIELD_DATE: str = Field(default="date_of_issue_x")
    ES_FIELD_COLLECTION: str = Field(default="collection_name")

    # Environment (for quick testing only; request can override)
    default_target_env: Literal["dev", "prod"] = Field(default="dev")

    def get_target_env(self, target_env: Optional[str]) -> Literal["dev", "prod"]:
        if target_env in ("dev", "prod"):
            return target_env  # type: ignore[return-value]
        return self.default_target_env

    # ---- Qdrant ----
    def qdrant_config(self, target_env: Literal["dev", "prod"]) -> tuple[str, Optional[str]]:
        if target_env == "dev":
            url = str(self._get_env("QDRANT_API_URL"))
            api_key = self._get_env_optional("QDRANT_API_KEY")
            return url, api_key
        url = str(self._get_env("QDRANT_URL"))
        api_key = self._get_env_optional("API_KEY")
        return url, api_key

    # ---- Elastic ----
    def elastic_config(self, target_env: Literal["dev", "prod"]) -> tuple[str, str, str]:
        if target_env == "dev":
            host = self._get_env_optional("DEV_ES_URL") or self._get_env_optional("ES_URL") or self._get_env_optional("ES_HOST")
            if not host:
                raise ValueError("Missing dev Elastic URL. Set DEV_ES_URL (preferred) or ES_URL / ES_HOST in .env.")
            user = self._get_env_optional("DEV_ES_USER") or self._get_env("ES_USER")
            password = self._get_env_optional("DEV_ES_PASS") or self._get_env("ES_PASS")
            return str(host), str(user), str(password)

        host = self._get_env_optional("PROD_ES_HOST") or self._get_env("ES_HOST")
        user = self._get_env_optional("PROD_ES_USER") or self._get_env("ES_USER")
        password = self._get_env_optional("PROD_ES_PASS") or self._get_env("ES_PASS")
        return str(host), str(user), str(password)

    # ---- helpers ----
    @staticmethod
    def _get_env(name: str) -> str:
        import os

        v = os.getenv(name)
        if not v:
            raise ValueError(f"Missing required env var: {name}")
        return v

    @staticmethod
    def _get_env_optional(name: str) -> Optional[str]:
        import os

        return os.getenv(name)

