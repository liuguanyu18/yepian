from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import csv
from io import StringIO
import json
from pathlib import Path
import re
import shutil
from typing import Any
from uuid import uuid4
from zipfile import ZipFile
from xml.etree import ElementTree


SUPPORTED_SUFFIXES = {".txt", ".md", ".markdown", ".json", ".csv", ".pdf", ".docx"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _write_json(path: Path, value: Any) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def _tokens(text: str) -> list[str]:
    normalized = text.lower()
    words = re.findall(r"[a-z0-9_²]+", normalized)
    chinese_blocks = re.findall(r"[\u3400-\u9fff]+", normalized)
    chinese = [block[index:index + 2] for block in chinese_blocks for index in range(max(1, len(block) - 1))]
    return words + chinese


class LocalKnowledgeStore:
    """Filesystem-backed document store and lightweight retrieval index.

    The public contract deliberately matches an external knowledge service so this
    implementation can later move to its own process without changing callers.
    """

    def __init__(self, root: Path):
        self.root = root.resolve()
        self.documents_root = self.root / "documents"
        self.documents_root.mkdir(parents=True, exist_ok=True)

    def status(self) -> dict[str, Any]:
        documents = self.list_documents()
        counts = Counter(item.get("status") or "pending" for item in documents)
        return {
            "configured": True,
            "provider": "local",
            "endpoint": None,
            "contract_version": "v1",
            "document_count": len(documents),
            "indexed_count": counts["indexed"],
            "processing_count": counts["processing"] + counts["pending"],
            "failed_count": counts["failed"],
            "supported_formats": sorted(SUPPORTED_SUFFIXES),
        }

    def list_documents(self) -> list[dict[str, Any]]:
        items = []
        for path in self.documents_root.glob("*/metadata.json"):
            try:
                items.append(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError):
                continue
        return sorted(items, key=lambda item: str(item.get("updated_at") or ""), reverse=True)

    def add_document(
        self,
        filename: str,
        content: bytes,
        *,
        source: str | None = None,
        collection: str = "aerospace",
        defer_index: bool = False,
    ) -> dict[str, Any]:
        safe_name = Path(filename).name
        suffix = Path(safe_name).suffix.lower()
        if suffix not in SUPPORTED_SUFFIXES:
            raise ValueError(f"unsupported document format: {suffix or 'unknown'}")
        if not content:
            raise ValueError("document is empty")
        if len(content) > 50 * 1024 * 1024:
            raise ValueError("document exceeds the 50 MB upload limit")
        document_id = f"doc_{uuid4().hex[:16]}"
        directory = self.documents_root / document_id
        directory.mkdir(parents=True)
        original = directory / f"original{suffix}"
        original.write_bytes(content)
        metadata = {
            "document_id": document_id,
            "name": safe_name,
            "type": suffix.lstrip(".").upper(),
            "size": len(content),
            "source": source or "本地上传",
            "collection": collection or "aerospace",
            "status": "processing",
            "error": None,
            "chunk_count": 0,
            "created_at": _now(),
            "updated_at": _now(),
        }
        _write_json(directory / "metadata.json", metadata)
        return metadata if defer_index else self.reindex(document_id)

    def reindex(self, document_id: str) -> dict[str, Any]:
        directory = self._directory(document_id)
        metadata = self._metadata(document_id)
        metadata.update({"status": "processing", "error": None, "updated_at": _now()})
        _write_json(directory / "metadata.json", metadata)
        original = next((path for path in directory.glob("original.*") if path.is_file()), None)
        if original is None:
            raise FileNotFoundError(f"original document not found: {document_id}")
        try:
            pages = self._extract(original)
            chunks = self._chunk(document_id, metadata, pages)
            _write_json(directory / "chunks.json", chunks)
            preview = "\n\n".join(page["text"] for page in pages)[:100_000]
            (directory / "preview.txt").write_text(preview, encoding="utf-8")
            metadata.update({"status": "indexed", "chunk_count": len(chunks), "error": None, "updated_at": _now()})
        except Exception as exc:
            metadata.update({"status": "failed", "error": str(exc), "updated_at": _now()})
        _write_json(directory / "metadata.json", metadata)
        return metadata

    def delete(self, document_id: str) -> None:
        directory = self._directory(document_id)
        shutil.rmtree(directory)

    def preview(self, document_id: str, limit: int = 20_000) -> dict[str, Any]:
        metadata = self._metadata(document_id)
        path = self._directory(document_id) / "preview.txt"
        return {"document": metadata, "content": path.read_text(encoding="utf-8", errors="replace")[:limit] if path.is_file() else ""}

    def content(self, document_id: str, chunk_id: str | None = None) -> dict[str, Any]:
        metadata = self._metadata(document_id)
        chunks = self._chunks(document_id)
        if chunk_id:
            chunks = [item for item in chunks if item.get("chunk_id") == chunk_id]
            if not chunks:
                raise FileNotFoundError(f"chunk not found: {chunk_id}")
        return {"document": metadata, "chunks": chunks[:20]}

    def search(self, query: str, top_k: int = 5, source_id: str | None = None, filters: dict[str, Any] | None = None) -> dict[str, Any]:
        query_tokens = _tokens(query)
        if not query_tokens:
            return {"items": [], "sources": [], "count": 0, "source_id": source_id}
        filters = filters or {}
        candidates = []
        for metadata in self.list_documents():
            if metadata.get("status") != "indexed":
                continue
            if source_id and metadata.get("collection") != source_id:
                continue
            if filters.get("document_id") and metadata.get("document_id") != filters["document_id"]:
                continue
            for chunk in self._chunks(str(metadata["document_id"])):
                frequencies = Counter(_tokens(str(chunk.get("content") or "")))
                matched = sum(min(frequencies[token], 3) for token in query_tokens)
                coverage = len({token for token in query_tokens if frequencies[token]}) / max(len(set(query_tokens)), 1)
                phrase_bonus = 2.0 if query.lower() in str(chunk.get("content") or "").lower() else 0.0
                score = matched + coverage * 4 + phrase_bonus
                minimum_matches = 1 if len(set(query_tokens)) <= 2 else 2
                if matched >= minimum_matches and coverage >= 0.2:
                    candidates.append((score, metadata, chunk))
        candidates.sort(key=lambda item: (-item[0], str(item[2].get("chunk_id"))))
        selected = candidates[:top_k]
        max_score = selected[0][0] if selected else 1.0
        items = []
        for score, metadata, chunk in selected:
            relevance = round(min(1.0, score / max(max_score, 1.0)), 4)
            items.append({
                "id": chunk["chunk_id"],
                "citation_id": f"cite_{chunk['chunk_id']}",
                "document_id": metadata["document_id"],
                "chunk_id": chunk["chunk_id"],
                "title": metadata["name"],
                "book_title": metadata["name"],
                "chapter": chunk.get("chapter"),
                "page": chunk.get("page"),
                "page_start": chunk.get("page"),
                "page_end": chunk.get("page"),
                "content": chunk["content"],
                "snippet": chunk["content"][:500],
                "source": metadata.get("source"),
                "relevance": relevance,
                "score": score,
                "metadata": {"collection": metadata.get("collection")},
            })
        sources = [{key: item.get(key) for key in ("citation_id", "document_id", "chunk_id", "title", "book_title", "chapter", "page", "page_start", "page_end", "relevance", "source", "snippet")} for item in items]
        return {"items": items, "sources": sources, "count": len(items), "source_id": source_id}

    def _directory(self, document_id: str) -> Path:
        if not re.fullmatch(r"doc_[a-f0-9]{16}", document_id):
            raise FileNotFoundError(document_id)
        directory = (self.documents_root / document_id).resolve()
        if not directory.is_dir() or self.documents_root not in directory.parents:
            raise FileNotFoundError(document_id)
        return directory

    def _metadata(self, document_id: str) -> dict[str, Any]:
        return json.loads((self._directory(document_id) / "metadata.json").read_text(encoding="utf-8"))

    def _chunks(self, document_id: str) -> list[dict[str, Any]]:
        path = self._directory(document_id) / "chunks.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []

    @staticmethod
    def _extract(path: Path) -> list[dict[str, Any]]:
        suffix = path.suffix.lower()
        if suffix in {".txt", ".md", ".markdown"}:
            return [{"page": 1, "chapter": None, "text": path.read_text(encoding="utf-8-sig", errors="replace")}]
        if suffix == ".json":
            value = json.loads(path.read_text(encoding="utf-8-sig"))
            return [{"page": 1, "chapter": None, "text": json.dumps(value, ensure_ascii=False, indent=2)}]
        if suffix == ".csv":
            rows = list(csv.reader(StringIO(path.read_text(encoding="utf-8-sig", errors="replace"))))
            return [{"page": 1, "chapter": None, "text": "\n".join(" | ".join(row) for row in rows)}]
        if suffix == ".pdf":
            try:
                from pypdf import PdfReader
            except ImportError as exc:
                raise RuntimeError("PDF parsing requires pypdf") from exc
            reader = PdfReader(str(path))
            return [{"page": index, "chapter": None, "text": page.extract_text() or ""} for index, page in enumerate(reader.pages, start=1)]
        if suffix == ".docx":
            with ZipFile(path) as archive:
                xml = archive.read("word/document.xml")
            root = ElementTree.fromstring(xml)
            namespace = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
            paragraphs = ["".join(node.text or "" for node in paragraph.findall(".//w:t", namespace)) for paragraph in root.findall(".//w:p", namespace)]
            return [{"page": 1, "chapter": None, "text": "\n".join(item for item in paragraphs if item.strip())}]
        raise ValueError(f"unsupported document format: {suffix}")

    @staticmethod
    def _chunk(document_id: str, metadata: dict[str, Any], pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        chunks = []
        sequence = 0
        for page in pages:
            text = re.sub(r"\r\n?", "\n", str(page.get("text") or "")).strip()
            if not text:
                continue
            raw_parts = [part.strip() for part in re.split(r"\n{2,}", text) if part.strip()]
            parts = [part[start:start + 1000] for part in raw_parts for start in range(0, len(part), 1000)]
            buffer = ""
            chapter = page.get("chapter")
            for part in parts:
                heading = re.match(r"^#{1,6}\s+(.+)$", part.splitlines()[0])
                if heading:
                    if buffer:
                        sequence += 1
                        chunks.append({"chunk_id": f"{document_id}_{sequence:05d}", "document_id": document_id, "content": buffer, "page": page.get("page"), "chapter": chapter, "title": metadata.get("name")})
                        buffer = ""
                    chapter = heading.group(1).strip()
                if buffer and len(buffer) + len(part) > 1200:
                    sequence += 1
                    chunks.append({"chunk_id": f"{document_id}_{sequence:05d}", "document_id": document_id, "content": buffer, "page": page.get("page"), "chapter": chapter, "title": metadata.get("name")})
                    buffer = ""
                buffer = f"{buffer}\n\n{part}".strip()
            if buffer:
                sequence += 1
                chunks.append({"chunk_id": f"{document_id}_{sequence:05d}", "document_id": document_id, "content": buffer, "page": page.get("page"), "chapter": chapter, "title": metadata.get("name")})
        if not chunks:
            raise ValueError("document parser produced no text")
        return chunks
