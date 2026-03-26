from __future__ import annotations

from typing import Any, Optional

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential


class QdrantHttpClient:
    def __init__(
        self,
        base_url: str,
        api_key: Optional[str],
        *,
        payload_title_field: str,
        payload_docid_field: str,
        payload_collection_field: str,
        payload_date_field: str,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.payload_title_field = payload_title_field
        self.payload_docid_field = payload_docid_field
        self.payload_collection_field = payload_collection_field
        self.payload_date_field = payload_date_field

    def _headers(self) -> dict[str, str]:
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self.api_key:
            headers["api-key"] = self.api_key
        return headers

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=0.5, max=5))
    async def list_collections(self) -> list[str]:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get(f"{self.base_url}/collections", headers=self._headers())
            resp.raise_for_status()
            data = resp.json()

        # Qdrant can return either `result` wrapper or raw structure depending on version.
        if isinstance(data, list):
            return [c.get("name") for c in data if isinstance(c, dict) and c.get("name")]
        if isinstance(data, dict):
            result = data.get("result") or data
            if isinstance(result, dict) and "collections" in result:
                cols = result["collections"]
                if isinstance(cols, list):
                    names: list[str] = []
                    for c in cols:
                        if isinstance(c, dict) and c.get("name"):
                            names.append(str(c["name"]))
                    return names
        return []

    async def scroll_search(
        self,
        *,
        collection_name: str,
        logical_collection_name: Optional[str],
        title: Optional[str],
        docid: Optional[str],
        mode: str,
        date_from: Optional[str],
        date_to: Optional[str],
        limit: int,
    ) -> list[dict[str, Any]]:
        """
        Uses /points/scroll with payload filters only.
        - exact: match.value on title/docid
        - fuzzy: match.text on title/docid (full-text token match, not edit-distance)
        """
        must: list[dict[str, Any]] = []

        if logical_collection_name:
            must.append(
                {
                    "key": self.payload_collection_field,
                    "match": {"value": logical_collection_name},
                }
            )

        if date_from or date_to:
            date_range: dict[str, Any] = {}
            if date_from:
                date_range["gte"] = date_from
            if date_to:
                date_range["lte"] = date_to
            must.append(
                {
                    "key": self.payload_date_field,
                    "range": date_range,
                }
            )

        if title:
            match_value: dict[str, Any]
            if mode == "exact":
                match_value = {"value": title}
            else:
                match_value = {"text": title}
            must.append(
                {
                    "key": self.payload_title_field,
                    "match": match_value,
                }
            )

        if docid:
            if mode == "exact":
                match_value = {"value": docid}
            else:
                match_value = {"text": docid}
            must.append(
                {
                    "key": self.payload_docid_field,
                    "match": match_value,
                }
            )

        payload_include = [self.payload_title_field, self.payload_docid_field, self.payload_collection_field, self.payload_date_field]

        order_by: Optional[dict[str, Any]] = None
        if date_from or date_to:
            order_by = {"key": self.payload_date_field, "direction": "desc"}

        filter_obj: Optional[dict[str, Any]] = {"must": must} if must else None

        next_offset: Optional[Any] = None
        results: list[dict[str, Any]] = []

        async with httpx.AsyncClient(timeout=60) as client:
            for _ in range(3):  # small page budget
                body: dict[str, Any] = {
                    "limit": min(200, limit - len(results)) if limit > len(results) else 0,
                    "with_payload": True,
                }
                if next_offset is not None:
                    body["offset"] = next_offset
                if filter_obj:
                    body["filter"] = filter_obj
                if order_by:
                    body["order_by"] = order_by

                if body["limit"] <= 0:
                    break

                resp = await client.post(
                    f"{self.base_url}/collections/{collection_name}/points/scroll",
                    headers=self._headers(),
                    json=body,
                )
                resp.raise_for_status()
                data = resp.json()
                points = data.get("result", {}).get("points", []) or []
                for p in points:
                    payload = p.get("payload") or {}
                    results.append(
                        {
                            "docid": payload.get(self.payload_docid_field),
                            "title": payload.get(self.payload_title_field),
                            "qdrant_collection": collection_name,
                        }
                    )

                next_offset = data.get("result", {}).get("next_page_offset")
                if not next_offset or len(results) >= limit:
                    break

        # Normalize: remove None docid/title
        cleaned: list[dict[str, Any]] = []
        for r in results:
            if r.get("docid") and r.get("title"):
                cleaned.append(r)
        return cleaned

