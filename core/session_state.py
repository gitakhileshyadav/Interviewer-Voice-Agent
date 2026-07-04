from __future__ import annotations
import logging
from typing import Any, Optional

logger = logging.getLogger(__name__)


class SessionState:
    _instance: Optional[SessionState] = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._init()
        return cls._instance

    def _init(self):
        self.resume_text = ""
        self.job_description_text = ""
        self.merged_doc_text = ""
        self.resume_analysis: Optional[Any] = None
        self.research_briefing = ""
        self.selected_session_ids: list[str] = []
        self.db: Optional[Any] = None
        self.embedder: Optional[Any] = None
        self.brain: Optional[Any] = None
        self.session_id: Optional[str] = None

    def clear_documents(self):
        self.resume_text = ""
        self.job_description_text = ""
        self.merged_doc_text = ""
        self.resume_analysis = None
        self.research_briefing = ""

    async def summarize_sessions(self, session_ids: list[str]) -> str:
        if not session_ids or not self.brain or not self.db:
            return ""
        summaries = []
        for sid in session_ids:
            try:
                history = await self.db.get_session_history(sid)
                if not history:
                    continue
                context = "\n".join(f"{m['role']}: {m['content'][:200]}" for m in history[-10:])
                summary = await self.brain.direct_query(
                    f"Summarize this interview session concisely (2-3 sentences):\n{context}",
                    max_tokens=200, temperature=0.3
                )
                summaries.append(summary)
            except Exception as e:
                logger.warning("Failed to summarize session %s: %s", sid, e)
        return "\n\n".join(summaries) if summaries else ""
