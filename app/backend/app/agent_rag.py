from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from threading import RLock

from .config import Settings
from .rag import HybridRAGEngine


class AgentRAGManager:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._lock = RLock()
        self._engines: dict[tuple[str, str], HybridRAGEngine] = {}

    def get(self, username: str, agent_id: str) -> HybridRAGEngine:
        key = (username.strip().lower(), agent_id)
        with self._lock:
            engine = self._engines.get(key)
            if engine is None:
                engine = HybridRAGEngine(
                    knowledge_dir=self.settings.agent_knowledge_dir_for(*key),
                    index_path=self.settings.agent_rag_index_path_for(*key),
                    chunk_size=self.settings.rag_chunk_size,
                    overlap=self.settings.rag_chunk_overlap,
                    ocr_mode=self.settings.document_ocr_enabled,
                    ocr_lang=self.settings.document_ocr_lang,
                    ocr_device=self.settings.document_ocr_device,
                    office_converter=self.settings.office_converter,
                    office_timeout_seconds=self.settings.office_converter_timeout,
                )
                self._engines[key] = engine
            return engine

    def remove(self, username: str, agent_id: str) -> None:
        key = (username.strip().lower(), agent_id)
        with self._lock:
            self._engines.pop(key, None)
        agent_root = self.settings.agent_knowledge_dir_for(*key).parent
        owner_key = hashlib.sha256(key[0].encode("utf-8")).hexdigest()
        if agent_root.parent != self.settings.agent_knowledge_dir / owner_key:
            raise ValueError("Agent 知识库路径校验失败。")
        shutil.rmtree(agent_root, ignore_errors=True)

    def status(self, username: str, agent_id: str) -> tuple[int, int, list[str]]:
        return self.get(username, agent_id).status()
