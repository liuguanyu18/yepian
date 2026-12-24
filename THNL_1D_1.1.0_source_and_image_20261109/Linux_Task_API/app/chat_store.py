from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import re
from typing import Any
from uuid import uuid4


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _title(value: str) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    # A model response containing only punctuation is not a useful sidebar title.
    if not text or not re.search(r"[\w\u4e00-\u9fff]", text):
        return "未命名会话"
    return text[:28]


class ChatStore:
    """Small file-backed store for general conversations."""

    def __init__(self, data_root: Path):
        self.root = Path(data_root).resolve() / "_chats"
        self.root.mkdir(parents=True, exist_ok=True)

    def create(self, first_message: str) -> dict[str, Any]:
        chat_id = f"chat_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid4().hex[:6]}"
        title = _title(first_message)
        payload = {
            "chat_id": chat_id,
            "title": title,
            "messages": [],
            "created_at": _now(),
            "updated_at": _now(),
        }
        self._write(chat_id, payload)
        return payload

    def get(self, chat_id: str) -> dict[str, Any]:
        path = self._path(chat_id)
        if not path.is_file():
            raise FileNotFoundError(chat_id)
        payload = json.loads(path.read_text(encoding="utf-8"))
        changed = False
        normalized = _title(payload.get("title") or "")
        if normalized != payload.get("title"):
            payload["title"] = normalized
            changed = True
        for message in payload.get("messages") or []:
            if isinstance(message, dict) and not message.get("message_id"):
                message["message_id"] = f"msg_{uuid4().hex}"
                changed = True
        if changed:
            self._write(chat_id, payload)
        return payload

    def list(self) -> list[dict[str, Any]]:
        items = []
        for path in self.root.glob("chat_*.json"):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                messages = payload.get("messages") or []
                run_ids = list(dict.fromkeys(
                    str(message["run_id"])
                    for message in messages
                    if isinstance(message, dict) and message.get("run_id")
                ))
                items.append({
                    **{key: payload.get(key) for key in ("chat_id", "created_at", "updated_at")},
                    "title": _title(payload.get("title") or ""),
                    "run_ids": run_ids,
                })
            except (OSError, json.JSONDecodeError):
                continue
        return sorted(items, key=lambda item: str(item.get("updated_at") or ""), reverse=True)

    def append_exchange(
        self,
        chat_id: str,
        user_content: str,
        assistant_content: str,
        mode: str,
        sources: list[dict[str, Any]] | None = None,
        skill: str | None = None,
    ) -> dict[str, Any]:
        payload = self.get(chat_id)
        messages = payload.setdefault("messages", [])
        timestamp = _now()
        messages.extend([
            {"message_id": f"msg_{uuid4().hex}", "role": "user", "content": user_content, "timestamp": timestamp},
            {
                "message_id": f"msg_{uuid4().hex}",
                "role": "assistant",
                "content": assistant_content,
                "mode": mode,
                "timestamp": timestamp,
                **({"sources": sources} if sources else {}),
                **({"skill": skill} if skill else {}),
            },
        ])
        payload["updated_at"] = _now()
        self._write(chat_id, payload)
        return payload

    def append_task(
        self,
        chat_id: str,
        run_id: str,
        input_text: str,
        *,
        status: str = "created",
    ) -> dict[str, Any]:
        """Append a tool-run marker to the same unified conversation."""
        payload = self.get(chat_id)
        messages = payload.setdefault("messages", [])
        if input_text and not any(
            message.get("role") == "user" and message.get("content", "").strip() == input_text.strip()
            for message in messages
            if isinstance(message, dict)
        ):
            messages.append({"message_id": f"msg_{uuid4().hex}", "role": "user", "content": input_text, "timestamp": _now()})
        messages.append(
            {
                "message_id": f"msg_{uuid4().hex}",
                "role": "assistant",
                "content": "已启动涡轮叶片设计任务",
                "mode": "turbine_design",
                "kind": "task",
                "run_id": run_id,
                "status": status,
                "timestamp": _now(),
            }
        )
        payload["updated_at"] = _now()
        self._write(chat_id, payload)
        return payload

    def append_phase2(
        self,
        chat_id: str,
        job_id: str,
        run_id: str | None = None,
        *,
        status: str = "running",
    ) -> dict[str, Any]:
        """Append an inline Phase2 progress card to the conversation timeline."""
        payload = self.get(chat_id)
        messages = payload.setdefault("messages", [])
        if not any(
            isinstance(message, dict)
            and message.get("kind") == "phase2"
            and message.get("job_id") == job_id
            for message in messages
        ):
            messages.append(
                {
                    "message_id": f"msg_{uuid4().hex}",
                    "role": "assistant",
                    "content": "已启动二阶段分析，进度与结果将持续更新在此卡片中。",
                    "mode": "general",
                    "kind": "phase2",
                    "job_id": job_id,
                    "run_id": run_id,
                    "status": status,
                    "timestamp": _now(),
                }
            )
        payload["updated_at"] = _now()
        self._write(chat_id, payload)
        return payload

    def delete_exchange(self, chat_id: str, user_message_id: str) -> dict[str, Any]:
        """Delete one user turn and every assistant message until the next user turn."""
        payload = self.get(chat_id)
        messages = payload.setdefault("messages", [])
        start = next(
            (index for index, message in enumerate(messages) if message.get("message_id") == user_message_id),
            None,
        )
        if start is None:
            raise FileNotFoundError(user_message_id)
        if messages[start].get("role") != "user":
            raise ValueError("only a user message can delete a conversation turn")
        end = start + 1
        while end < len(messages) and messages[end].get("role") != "user":
            end += 1
        del messages[start:end]
        payload["updated_at"] = _now()
        self._write(chat_id, payload)
        return payload

    def rename(self, chat_id: str, title: str) -> dict[str, Any]:
        payload = self.get(chat_id)
        payload["title"] = _title(title)
        payload["updated_at"] = _now()
        self._write(chat_id, payload)
        return payload

    def delete(self, chat_id: str) -> None:
        path = self._path(chat_id)
        if not path.is_file():
            raise FileNotFoundError(chat_id)
        path.unlink()

    def _path(self, chat_id: str) -> Path:
        if not re.fullmatch(r"chat_[A-Za-z0-9_-]+", chat_id):
            raise FileNotFoundError(chat_id)
        return self.root / f"{chat_id}.json"

    def _write(self, chat_id: str, payload: dict[str, Any]) -> None:
        path = self._path(chat_id)
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(path)
