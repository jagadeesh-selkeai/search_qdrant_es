from __future__ import annotations

from typing import Any, Optional

from elasticsearch import AsyncElasticsearch
from tenacity import retry, stop_after_attempt, wait_exponential


def _escape_wildcard(value: str) -> str:
    # Escape wildcard meta characters so we only treat the user input literally.
    return (
        value.replace("\\", "\\\\")
        .replace("*", "\\*")
        .replace("?", "\\?")
    )


class ElasticSearchService:
    def __init__(
        self,
        host: str,
        username: str,
        password: str,
        *,
        index: str,
        field_title: str,
        field_docid: str,
        field_date: str,
        field_collection: str,
    ) -> None:
        self.host = host
        self.username = username
        self.password = password
        self.index = index
        self.field_title = field_title
        self.field_docid = field_docid
        self.field_date = field_date
        self.field_collection = field_collection

        # Elastic runs over HTTPS normally; for your IP-based endpoints we assume HTTP.
        self._es: Optional[AsyncElasticsearch] = None

    async def _client(self) -> AsyncElasticsearch:
        if self._es is not None:
            return self._es
        self._es = AsyncElasticsearch(
            hosts=[self.host],
            basic_auth=(self.username, self.password),
            request_timeout=30,
            retry_on_timeout=True,
            max_retries=2,
        )
        return self._es

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=0.5, max=5))
    async def search(
        self,
        *,
        mode: str,
        title: Optional[str],
        docid: Optional[str],
        logical_collection_name: Optional[str],
        date_from: Optional[str],
        date_to: Optional[str],
        limit: int,
    ) -> list[dict[str, Any]]:
        es = await self._client()

        filter_clauses: list[dict[str, Any]] = []
        if logical_collection_name:
            filter_clauses.append({"term": {self.field_collection: logical_collection_name}})
        if date_from or date_to:
            range_obj: dict[str, Any] = {}
            if date_from:
                range_obj["gte"] = date_from
            if date_to:
                range_obj["lte"] = date_to
            filter_clauses.append({"range": {self.field_date: range_obj}})

        should_clauses: list[dict[str, Any]] = []

        # Title / doc searches
        if title:
            if mode == "exact":
                should_clauses.append(
                    {"match_phrase": {self.field_title: {"query": title}}}
                )
            else:
                should_clauses.append(
                    {
                        "match": {
                            self.field_title: {
                                "query": title,
                                "fuzziness": "AUTO",
                            }
                        }
                    }
                )

        if docid:
            if mode == "exact":
                should_clauses.append({"term": {self.field_docid: docid}})
            else:
                # docid is `keyword` in mapping, so fuzzy matching isn't native.
                # Use wildcard "contains" to approximate fuzzy doc-number search.
                escaped = _escape_wildcard(docid)
                should_clauses.append(
                    {
                        "wildcard": {
                            self.field_docid: {
                                "value": f"*{escaped}*",
                                "case_insensitive": True,
                            }
                        }
                    }
                )

        if should_clauses:
            query: dict[str, Any] = {
                "bool": {
                    "filter": filter_clauses,
                    "should": should_clauses,
                    "minimum_should_match": 1,
                }
            }
        else:
            # "Added this year" use-case.
            query = {"bool": {"filter": filter_clauses}} if filter_clauses else {"match_all": {}}

        body: dict[str, Any] = {
            "query": query,
            "size": limit,
            "_source": [self.field_docid, self.field_title],
            "track_total_hits": False,
        }

        # If filtering by date, sort so "latest added" shows first.
        if date_from or date_to:
            body["sort"] = [{self.field_date: {"order": "desc"}}]

        resp = await es.search(index=self.index, body=body)
        hits = resp.get("hits", {}).get("hits", []) or []

        results: list[dict[str, Any]] = []
        for h in hits:
            src = h.get("_source") or {}
            results.append(
                {
                    "docid": src.get(self.field_docid),
                    "title": src.get(self.field_title),
                    "score": h.get("_score"),
                }
            )
        return [r for r in results if r.get("docid") and r.get("title")]

