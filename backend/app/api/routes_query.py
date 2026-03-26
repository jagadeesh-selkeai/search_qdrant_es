from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from fastapi.responses import JSONResponse

from app.core.config import Settings
from app.core.security import require_apis_api_key
from app.models.schemas import QueryRequest, QueryResponse
from app.services.query_service import QueryService
from app.utils.exports import load_export


router = APIRouter()


def get_settings() -> Settings:
    # FastAPI dependency: instantiate per request is fine for small workloads.
    return Settings()


@router.get("/apis/health")
async def health() -> dict:
    return {"status": "ok"}


@router.post("/apis/query", response_model=QueryResponse)
async def query(
    payload: QueryRequest,
    x_api_key: Optional[str] = Header(default=None, convert_underscores=False),
    settings: Settings = Depends(get_settings),
) -> QueryResponse:
    require_apis_api_key(x_api_key, settings)
    service = QueryService(settings)
    return await service.execute(payload)


@router.get("/apis/exports/{export_id}")
async def exports_download(
    export_id: str,
    export_key: str = Query(..., description="Export key returned by /apis/query"),
    x_api_key: Optional[str] = Header(default=None, convert_underscores=False),
    settings: Settings = Depends(get_settings),
) -> JSONResponse:
    require_apis_api_key(x_api_key, settings)
    try:
        data = load_export(export_id, export_key=export_key)
    except PermissionError as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    return JSONResponse(content=data)

