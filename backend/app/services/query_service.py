from __future__ import annotations

import math
from typing import Any, Optional

from fastapi import HTTPException

from app.core.config import Settings
from app.models.schemas import QueryRequest, QueryResponse, SearchHit, SearchMode
from app.services.elastic_client import ElasticSearchService
from app.services.qdrant_client import QdrantHttpClient
from app.utils.exports import export_payload


def _year_to_range(year: int) -> tuple[str, str]:
    return f"{year}-01-01", f"{year}-12-31"


class QueryService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def execute(self, req: QueryRequest) -> QueryResponse:
        target_env = self.settings.get_target_env(req.target_env)
        limit = min(req.limit, self.settings.MAX_LIMIT)

        title = req.title
        docid = req.docid
        if req.q:
            # Best-effort: search both title + docid when `q` is provided.
            title = title or req.q
            docid = docid or req.q

        date_from = req.date_from
        date_to = req.date_to
        if req.year and not (req.date_from or req.date_to):
            date_from, date_to = _year_to_range(req.year)

        logical_collection_name = req.collection_name

        # Exact-first then fuzzy (auto behavior)
        if req.mode == SearchMode.auto:
            phases: list[str] = ["exact", "fuzzy"]
        else:
            phases = [req.mode.value]

        applied_filters: dict[str, Any] = {
            "target_env": target_env,
            "collection_name": logical_collection_name,
            "title": title,
            "docid": docid,
            "date_from": date_from,
            "date_to": date_to,
        }

        merged: dict[str, SearchHit] = {}
        exact_filled = False

        es_host, es_user, es_pass = self.settings.elastic_config(target_env)
        elastic = ElasticSearchService(
            es_host,
            es_user,
            es_pass,
            index=self.settings.ES_INDEX,
            field_title=self.settings.ES_FIELD_TITLE,
            field_docid=self.settings.ES_FIELD_DOCID,
            field_date=self.settings.ES_FIELD_DATE,
            field_collection=self.settings.ES_FIELD_COLLECTION,
        )

        q_url, q_key = self.settings.qdrant_config(target_env)
        qdrant = QdrantHttpClient(
            q_url,
            q_key,
            payload_title_field=self.settings.QDRANT_PAYLOAD_TITLE_FIELD,
            payload_docid_field=self.settings.QDRANT_PAYLOAD_DOCID_FIELD,
            payload_collection_field=self.settings.QDRANT_PAYLOAD_COLLECTION_FIELD,
            payload_date_field=self.settings.QDRANT_PAYLOAD_DATE_FIELD,
        )

        qdrant_collections: list[str] = []
        if phases:
            # Resolve collections once.
            if self.settings.QDRANT_COLLECTIONS:
                qdrant_collections = [c.strip() for c in self.settings.QDRANT_COLLECTIONS.split(",") if c.strip()]
            else:
                qdrant_collections = await qdrant.list_collections()

        if not qdrant_collections:
            # We'll still run Elastic-only (Qdrant may be empty/misconfigured).
            qdrant_collections = []

        for phase in phases:

            # Search both sources in parallel.
            elastic_task = elastic.search(
                mode=phase,
                title=title,
                docid=docid,
                logical_collection_name=logical_collection_name,
                date_from=date_from,
                date_to=date_to,
                limit=limit,
            )

            qdrant_task = self._search_qdrant_across_collections(
                qdrant,
                qdrant_collections,
                logical_collection_name=logical_collection_name,
                title=title,
                docid=docid,
                mode=phase,
                date_from=date_from,
                date_to=date_to,
                limit=limit,
            )

            elastic_results, qdrant_results = await self._gather_two(elastic_task, qdrant_task)

            # Merge: prefer exact over fuzzy on duplicates.
            for r in elastic_results:
                doc = r["docid"]
                if not doc:
                    continue
                # If exact found first, keep it.
                keep = True
                if doc in merged:
                    keep = phase == "exact"  # exact wins over fuzzy
                if keep:
                    merged[doc] = SearchHit(
                        docid=doc,
                        title=r["title"],
                        source="elastic",
                        score=r.get("score"),
                    )

            for r in qdrant_results:
                doc = r["docid"]
                if not doc:
                    continue
                keep = True
                if doc in merged:
                    keep = phase == "exact"
                if keep:
                    merged[doc] = SearchHit(
                        docid=doc,
                        title=r["title"],
                        source="qdrant",
                        score=r.get("score"),
                    )

            if len(merged) >= limit:
                if phase == "exact":
                    exact_filled = True
                break

        # Decide used_mode for response.
        if req.mode == SearchMode.exact:
            used_mode = "exact"
        elif req.mode == SearchMode.fuzzy:
            used_mode = "fuzzy"
        else:
            used_mode = "exact" if exact_filled else "mixed"

        results = list(merged.values())

        # Prefer Elastic score ordering if available; otherwise keep insertion order.
        def _sort_key(h: SearchHit) -> tuple[bool, float]:
            score = h.score if h.score is not None else -1.0
            return (h.score is None, -score)

        results.sort(key=_sort_key)
        results = results[:limit]

        export_meta: Optional[dict[str, Any]] = None
        resp = QueryResponse(
            used_mode=used_mode,  # type: ignore[arg-type]
            target_env=target_env,
            applied_filters=applied_filters,
            results=results,
        )

        if req.export:
            export_handle = export_payload(resp.model_dump(), export_dir=None)
            export_meta = {
                "export_id": export_handle.export_id,
                "export_key": export_handle.export_key,
            }
            resp.export = {
                **export_meta,
                "download_url": f"/apis/exports/{export_handle.export_id}",
            }

        return resp

    async def _gather_two(self, a: Any, b: Any) -> tuple[Any, Any]:
        # Run both in parallel; if one fails, still return the other.
        import asyncio

        try:
            res = await asyncio.gather(a, b, return_exceptions=True)
        except Exception as e:
            raise HTTPException(status_code=502, detail=str(e))

        left, right = res[0], res[1]
        left_ok = not isinstance(left, Exception)
        right_ok = not isinstance(right, Exception)

        if left_ok and right_ok:
            return left, right
        if left_ok and not right_ok:
            return left, []
        if right_ok and not left_ok:
            return [], right

        # Both failed
        raise HTTPException(status_code=502, detail=str(left))

    async def _search_qdrant_across_collections(
        self,
        qdrant: QdrantHttpClient,
        qdrant_collections: list[str],
        *,
        logical_collection_name: Optional[str],
        title: Optional[str],
        docid: Optional[str],
        mode: str,
        date_from: Optional[str],
        date_to: Optional[str],
        limit: int,
    ) -> list[dict[str, Any]]:
        if not qdrant_collections:
            return []

        per_collection = max(1, int(math.ceil(limit / len(qdrant_collections))))

        import asyncio

        sem = asyncio.Semaphore(6)

        async def run_one(col: str) -> list[dict[str, Any]]:
            async with sem:
                hits = await qdrant.scroll_search(
                    collection_name=col,
                    logical_collection_name=logical_collection_name,
                    title=title,
                    docid=docid,
                    mode=mode,
                    date_from=date_from,
                    date_to=date_to,
                    limit=per_collection,
                )
                # Give approximate score so UI/ordering is stable.
                score = 1.0 if mode == "exact" else 0.5
                for h in hits:
                    h["score"] = score
                return hits

        all_hits = await asyncio.gather(*(run_one(c) for c in qdrant_collections))
        merged: dict[str, dict[str, Any]] = {}
        for hits in all_hits:
            for h in hits:
                doc = h.get("docid")
                if not doc:
                    continue
                # Exact phase wins.
                if doc not in merged or mode == "exact":
                    merged[doc] = h
        return list(merged.values())

