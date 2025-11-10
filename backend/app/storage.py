from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional
from uuid import uuid4
from datetime import datetime, timezone


class ConversationStorage:
    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def list_conversations(self) -> List[Dict[str, str]]:
        conversations = []
        for file in sorted(self.base_dir.glob("*.json")):
            data = self._read(file)
            conversations.append(
                {
                    "id": data["id"],
                    "title": data["title"],
                    "updated_at": data["updated_at"],
                    "message_count": len(data["messages"]),
                }
            )
        conversations.sort(key=lambda c: c["updated_at"], reverse=True)
        return conversations

    def get_conversation(self, conversation_id: str) -> Optional[Dict]:
        path = self._path(conversation_id)
        if not path.exists():
            return None
        return self._read(path)

    def upsert_conversation(self, data: Dict) -> Dict:
        data["updated_at"] = datetime.now(timezone.utc).isoformat()
        self._write(self._path(data["id"]), data)
        return data

    def create_conversation(self, title: str) -> Dict:
        conversation_id = uuid4().hex
        now = datetime.now(timezone.utc).isoformat()
        conversation = {
            "id": conversation_id,
            "title": title or "New conversation",
            "created_at": now,
            "updated_at": now,
            "messages": [],
        }
        self._write(self._path(conversation_id), conversation)
        return conversation

    def append_message(self, conversation_id: str, role: str, content: str) -> Dict:
        conversation = self.get_conversation(conversation_id)
        if not conversation:
            raise ValueError(f"Conversation {conversation_id} not found.")
        conversation["messages"].append({"role": role, "content": content})
        if role == "user" and conversation["messages"]:
            conversation["title"] = conversation["title"] or content[:60]
        return self.upsert_conversation(conversation)

    def _path(self, conversation_id: str) -> Path:
        return self.base_dir / f"{conversation_id}.json"

    def _read(self, path: Path) -> Dict:
        return json.loads(path.read_text(encoding="utf-8"))

    def _write(self, path: Path, data: Dict) -> None:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

