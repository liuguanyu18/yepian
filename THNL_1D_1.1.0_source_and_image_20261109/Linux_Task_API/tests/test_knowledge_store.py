from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from app.knowledge_store import LocalKnowledgeStore


class KnowledgeStoreTests(unittest.TestCase):
    def test_document_lifecycle_and_retrieval(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = LocalKnowledgeStore(Path(directory))
            document = store.add_document(
                "涡轮冷却资料.md",
                "# 涡轮叶片冷却\n\n常见方法包括气膜冷却、冲击冷却和内部对流冷却。".encode("utf-8"),
                source="测试资料",
            )
            self.assertEqual(document["status"], "indexed")
            self.assertGreater(document["chunk_count"], 0)
            result = store.search("涡轮叶片有哪些冷却方式", top_k=3)
            self.assertGreater(result["count"], 0)
            self.assertEqual(result["items"][0]["document_id"], document["document_id"])
            self.assertIn("citation_id", result["sources"][0])
            preview = store.preview(document["document_id"])
            self.assertIn("气膜冷却", preview["content"])
            content = store.content(document["document_id"], result["items"][0]["chunk_id"])
            self.assertEqual(len(content["chunks"]), 1)
            store.delete(document["document_id"])
            self.assertEqual(store.list_documents(), [])


if __name__ == "__main__":
    unittest.main()
