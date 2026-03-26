from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI

from app.api.routes_query import router as query_router
from app.slack.routes_slack import router as slack_router


load_dotenv(dotenv_path=str(Path(__file__).resolve().parents[3] / ".env"))

app = FastAPI(title="Query Gateway (Qdrant + Elastic) API")

app.include_router(query_router)
app.include_router(slack_router)

