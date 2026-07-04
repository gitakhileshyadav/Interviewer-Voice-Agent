import logging
from datetime import datetime, timedelta, timezone

from admin.log_database import AdminLogDB
from core.brain import Brain

logger = logging.getLogger(__name__)


class LogAgent:
    def __init__(self, db: AdminLogDB):
        self.db = db
        self.brain = Brain()

    async def generate_daily_report(self, days: int = 1) -> str:
        since = (datetime.now(tz=timezone.utc) - timedelta(days=days)).isoformat()
        recent = self.db.get_recent_logs(limit=200)
        errors = self.db.get_error_summary(limit=20)
        stats = self.db.get_agent_stats()

        context_parts = [f"=== Recent Logs ({len(recent)} entries) ==="]
        for r in recent[:30]:
            context_parts.append(f"[{r['level']}] {r['logger']}: {r['message'][:120]}")
        if errors:
            context_parts.append(f"\n=== Errors ({len(errors)}) ===")
            for e in errors[:10]:
                context_parts.append(f"[{e['timestamp']}] {e['logger']}: {e['message'][:120]}")
        if stats:
            context_parts.append(f"\n=== Stats ===")
            for s in stats[:15]:
                context_parts.append(f"  {s['logger']} [{s['level']}]: {s['count']}")

        prompt = (
            "You are an admin log analyst. Summarize the following application logs.\n"
            "Include: key events, error patterns, agent performance, user activity.\n"
            "Keep it concise (3-5 paragraphs).\n\n"
            + "\n".join(context_parts)
        )
        try:
            return await self.brain.direct_query(prompt, max_tokens=800, temperature=0.3)
        except Exception as e:
            logger.error("LogAgent report failed: %s", e)
            return f"[Log analysis failed: {e}]"
