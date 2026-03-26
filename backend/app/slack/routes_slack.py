from __future__ import annotations

import hmac
import hashlib
import shlex
from typing import Any, Dict, Optional

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request

from app.core.config import Settings
from app.core.security import require_apis_api_key
from app.models.schemas import QueryRequest, SearchMode
from app.services.query_service import QueryService


router = APIRouter()


def get_settings() -> Settings:
    return Settings()


def _parse_kv_text(text: str) -> dict[str, str]:
    """
    Slack slash-command `text` is typically: key=value key2="some value" free_form_q
    """
    tokens = shlex.split(text or "")
    out: dict[str, str] = {}
    free_form: list[str] = []
    for t in tokens:
        if "=" in t:
            k, v = t.split("=", 1)
            out[k.strip()] = v.strip()
        else:
            free_form.append(t)
    if free_form and "q" not in out:
        out["q"] = " ".join(free_form)
    return out


async def _verify_slack_signature(request: Request, settings: Settings) -> None:
    # If signing secret isn't configured, we allow in dev.
    if not settings.SLACK_SIGNING_SECRET:
        return

    timestamp = request.headers.get("X-Slack-Request-Timestamp")
    signature = request.headers.get("X-Slack-Signature")
    if not timestamp or not signature:
        raise HTTPException(status_code=401, detail="Missing Slack signature headers.")

    try:
        ts_int = int(timestamp)
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid Slack timestamp.")

    import time

    if abs(time.time() - ts_int) > 60 * 5:
        raise HTTPException(status_code=401, detail="Slack signature timestamp too old.")

    raw_body = await request.body()
    body_str = raw_body.decode("utf-8")
    base_string = f"v0:{timestamp}:{body_str}"
    computed = "v0=" + hmac.new(
        settings.SLACK_SIGNING_SECRET.encode("utf-8"),
        base_string.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(computed, signature):
        raise HTTPException(status_code=401, detail="Slack signature verification failed.")


async def _post_to_incoming_webhook(webhook_url: str, text: str) -> None:
    async with httpx.AsyncClient(timeout=20) as client:
        await client.post(webhook_url, json={"text": text})


@router.post("/slack/slash-query")
async def slack_slash_query(
    request: Request,
    background: BackgroundTasks,
    settings: Settings = Depends(get_settings),
) -> Dict[str, Any]:
    """
    Slack Slash Command entrypoint.
    Slack will call this endpoint; we immediately run the query and respond within 3 seconds.
    """
    await _verify_slack_signature(request, settings)

    form = await request.form()
    form_text = str(form.get("text") or "")
    parsed = _parse_kv_text(form_text)

    mode = parsed.get("mode", "auto")
    try:
        mode_enum = SearchMode(mode)
    except ValueError:
        mode_enum = SearchMode.auto

    target_env = parsed.get("env", parsed.get("target_env", settings.default_target_env))

    query_req = QueryRequest(
        target_env=target_env if target_env in ("dev", "prod") else settings.default_target_env,
        mode=mode_enum,
        collection_name=parsed.get("collection") or parsed.get("collection_name"),
        title=parsed.get("title"),
        docid=parsed.get("docid") or parsed.get("document_number") or parsed.get("document_numver") or parsed.get("doc_number"),
        q=parsed.get("q"),
        year=int(parsed["year"]) if parsed.get("year") else None,
        date_from=parsed.get("date_from"),
        date_to=parsed.get("date_to"),
        limit=int(parsed["limit"]) if parsed.get("limit") else settings.DEFAULT_LIMIT,
        export=False,
    )

    service = QueryService(settings)
    resp = await service.execute(query_req)

    if not resp.results:
        text = f"No results found (mode={resp.used_mode})."
    else:
        top = resp.results[: min(len(resp.results), query_req.limit)]
        lines = [f"*Top {len(top)} results* (mode={resp.used_mode}, env={resp.target_env})"]
        for i, r in enumerate(top, start=1):
            lines.append(f"{i}. `{r.docid}` - {r.title}")
        text = "\n".join(lines)

    # Optional: also post to incoming webhook if configured.
    if settings.SLACK_WEBHOOK_URL:
        background.add_task(_post_to_incoming_webhook, settings.SLACK_WEBHOOK_URL, text)

    return {"response_type": "ephemeral", "text": text}

