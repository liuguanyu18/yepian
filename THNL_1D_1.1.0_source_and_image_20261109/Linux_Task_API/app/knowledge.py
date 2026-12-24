from __future__ import annotations

from typing import Any

import requests

from .config import Settings
from .models import KnowledgeQuery
from .knowledge_store import LocalKnowledgeStore


class KnowledgeGateway:
    """Optional adapter for a future HTTP knowledge retrieval service."""

    def __init__(self, settings: Settings):
        self.base_url = settings.knowledge_api_url
        self.api_key = settings.knowledge_api_key
        self.timeout = settings.knowledge_timeout_seconds
        self.local = LocalKnowledgeStore(settings.knowledge_data_root)

    def status(self) -> dict[str, Any]:
        if not self.base_url:
            return self.local.status()
        return {"configured": True, "provider": "http", "endpoint": self.base_url, "contract_version": "v1"}

    def search(self, request: KnowledgeQuery) -> dict[str, Any]:
        if not self.base_url:
            return self.local.search(request.query or "", request.top_k, request.source_id, request.filters)
        payload = {
            "query": request.query,
            "source_id": request.source_id,
            "top_k": request.top_k,
            "filters": request.filters,
        }
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        response = requests.post(
            f"{self.base_url}/search",
            json=payload,
            headers=headers,
            timeout=self.timeout,
        )
        response.raise_for_status()
        raw = response.json()
        raw_items = raw if isinstance(raw, list) else raw.get("items") or raw.get("results") or raw.get("documents") or []
        items = []
        for index, item in enumerate(raw_items):
            if isinstance(item, str):
                item = {"content": item}
            if not isinstance(item, dict):
                continue
            content = item.get("content") or item.get("text") or item.get("snippet")
            if not content:
                continue
            metadata = item.get("metadata") or {}
            book_title = str(item.get("book_title") or metadata.get("book_title") or metadata.get("book") or "")
            chapter = str(item.get("chapter") or metadata.get("chapter") or "")
            page = item.get("page") if item.get("page") is not None else metadata.get("page")
            relevance = item.get("relevance") if item.get("relevance") is not None else item.get("score")
            items.append({
                "id": str(item.get("id") or index + 1),
                "citation_id": str(item.get("citation_id") or f"cite_{item.get('id') or index + 1}"),
                "document_id": item.get("document_id") or metadata.get("document_id"),
                "chunk_id": item.get("chunk_id") or metadata.get("chunk_id"),
                "title": str(item.get("title") or item.get("name") or f"知识片段 {index + 1}"),
                "content": str(content),
                "snippet": str(item.get("snippet") or content)[:500],
                "source": item.get("source") or item.get("url"),
                "book_title": book_title or None,
                "chapter": chapter or None,
                "page": page,
                "relevance": relevance,
                "score": item.get("score"),
                "metadata": metadata,
            })
        sources = [
            {
                "citation_id": item.get("citation_id"),
                "document_id": item.get("document_id"),
                "chunk_id": item.get("chunk_id"),
                "title": item.get("title"),
                "book_title": item.get("book_title"),
                "chapter": item.get("chapter"),
                "page": item.get("page"),
                "relevance": item.get("relevance"),
                "source": item.get("source"),
                "snippet": item.get("snippet"),
            }
            for item in items
        ]
        return {"items": items, "sources": sources, "count": len(items), "source_id": request.source_id}

    def list_documents(self) -> list[dict[str, Any]]:
        if self.base_url:
            result = self._request("GET", "/documents")
            return result if isinstance(result, list) else result.get("items", [])
        return self.local.list_documents()

    def add_document(self, filename: str, content: bytes, source: str | None = None, collection: str = "aerospace", defer_index: bool = False) -> dict[str, Any]:
        if self.base_url:
            raise RuntimeError("document upload for an external provider must use its administration API")
        return self.local.add_document(filename, content, source=source, collection=collection, defer_index=defer_index)

    def preview_document(self, document_id: str) -> dict[str, Any]:
        if self.base_url:
            return self._request("GET", f"/documents/{document_id}/preview")
        return self.local.preview(document_id)

    def document_content(self, document_id: str, chunk_id: str | None = None) -> dict[str, Any]:
        if self.base_url:
            suffix = f"?chunk_id={chunk_id}" if chunk_id else ""
            return self._request("GET", f"/documents/{document_id}/content{suffix}")
        return self.local.content(document_id, chunk_id)

    def reindex_document(self, document_id: str) -> dict[str, Any]:
        if self.base_url:
            return self._request("POST", f"/documents/{document_id}/reindex")
        return self.local.reindex(document_id)

    def delete_document(self, document_id: str) -> None:
        if self.base_url:
            self._request("DELETE", f"/documents/{document_id}")
            return
        self.local.delete(document_id)

    def _request(self, method: str, path: str) -> Any:
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        response = requests.request(method, f"{self.base_url}{path}", headers=headers, timeout=self.timeout)
        response.raise_for_status()
        return response.json() if response.content else {}

    @staticmethod
    def to_markdown(result: dict[str, Any]) -> str:
        sections = ["# 任务检索知识\n"]
        for index, item in enumerate(result.get("items") or [], start=1):
            sections.append(f"## {index}. {item['title']}\n")
            if item.get("book_title"):
                sections.append(f"书名：{item['book_title']}\n")
            if item.get("chapter"):
                sections.append(f"章节：{item['chapter']}\n")
            if item.get("page") is not None:
                sections.append(f"页码：{item['page']}\n")
            if item.get("source"):
                sections.append(f"来源：{item['source']}\n")
            if item.get("relevance") is not None:
                sections.append(f"相关度：{item['relevance']}\n")
            if item.get("score") is not None:
                sections.append(f"相关度：{item['score']}\n")
            sections.append(str(item["content"]).strip() + "\n")
        return "\n".join(sections).strip() + "\n"
