"""
core/agents/supervisor_agent.py
===============================
Supervisor Agent that routes between sub-agents, monitors progress,
logs all steps, and compiles the final Interview Briefing report.
"""

from __future__ import annotations
import json
import logging
import re
from typing import Optional

from core.agents.models import (
    AgentState,
    InterviewBriefing,
    CompanyResearch,
    GitHubRepoInfo,
)

logger = logging.getLogger(__name__)

SUPERVISOR_PROMPT = """You are the Supervisor Agent for an interview coaching system. Your role is to:
1. Decide which agent should run next based on the current state
2. Monitor and log agent outputs for quality
3. When all research is complete, compile a comprehensive Interview Briefing

Current state summary:
- Resume analysis complete: {analysis_status}
- GitHub repos researched: {github_count}
- Companies researched: {company_count}
- Other links researched: {links_count}

Analysis findings:
{analysis_findings}

Research findings:
{research_findings}

Log:
{log}

Based on this, decide the next action. Reply with EXACTLY ONE of:
- "resume_analysis" if no analysis has been done yet
- "research" if there are GitHub links, companies, or URLs to investigate
- "compile" if all data has been gathered

Then, if the decision is "compile", also provide the briefing as JSON:
{{
  "decision": "compile",
  "briefing": {{
    "candidate_profile": "Brief summary of candidate",
    "key_skills": ["skill1", ...],
    "experience_highlights": ["highlight1", ...],
    "gaps_to_probe": ["gap1", ...],
    "recommended_focus_areas": ["area1", ...],
    "interview_questions_suggestions": ["question1", ...]
  }}
}}

Otherwise just: {{"decision": "resume_analysis"}} or {{"decision": "research"}}
"""


BRIEFING_COMPILE_PROMPT = """You are the Supervisor Agent. Compile the final Interview Briefing from all research data.

Candidate Analysis:
{analysis}

Company Research:
{company_research}

GitHub Repos:
{github_repos}

Other Findings:
{other_findings}

Return a comprehensive briefing as valid JSON with fields:
{{
  "candidate_profile": "Detailed summary of the candidate's background and fit",
  "key_skills": ["skill1", ...],
  "experience_highlights": ["relevant experience", ...],
  "gaps_to_probe": ["skills or experience gaps to explore in the interview", ...],
  "recommended_focus_areas": ["areas the interview should focus on", ...],
  "company_research_summary": "What was learned about the companies",
  "github_quality_assessment": "Assessment of code quality from repos",
  "interview_questions_suggestions": ["specific questions to ask", ...],
  "raw_findings": "All raw research data concatenated"
}}
Return ONLY valid JSON."""


class SupervisorAgent:
    def __init__(self, llm_callback=None, progress_callback=None):
        self.llm_callback = llm_callback
        self.progress_callback = progress_callback

    async def run(self, state: AgentState) -> tuple[str, AgentState]:
        if self.progress_callback:
            self.progress_callback("supervising")

        state.log.append(f"Supervisor: evaluating state (analysis={'done' if state.resume_analysis else 'pending'}, "
                         f"repos={len(state.github_repos)}, companies={len(state.company_research)})")

        # Check if all data is ready and compile briefing
        if state.resume_analysis and self._research_done(state):
            if self.progress_callback:
                self.progress_callback("compiling_briefing")
            state.briefing = await self._compile_briefing(state)
            state.log.append("Supervisor: briefing compiled")
            return None, state  # fall through to route()

        # Let route() decide next agent
        return None, state

    async def route(self, state: AgentState) -> str:
        """Decide which agent to run next based on state."""
        if not state.resume_analysis:
            return "resume_analysis"

        if self._has_research_targets(state):
            return "research"

        return "compile"

    async def _compile_briefing(self, state: AgentState) -> InterviewBriefing:
        """Compile the final briefing from all gathered data."""
        analysis_str = json.dumps(state.resume_analysis.model_dump(), indent=2) if state.resume_analysis else "N/A"
        company_str = "\n".join(f"- {c.name}: {c.description or 'N/A'}" for c in state.company_research) or "None"
        github_str = "\n".join(
            f"- {r.name} ({r.language}, {r.stars}★): {r.description or ''}"
            for r in state.github_repos
        ) or "None"
        other_str = "\n".join(
            f"- {f.source}: {f.summary or f.content[:100]}"
            for f in state.other_findings
        ) or "None"

        prompt = BRIEFING_COMPILE_PROMPT.format(
            analysis=analysis_str,
            company_research=company_str,
            github_repos=github_str,
            other_findings=other_str,
        )

        raw = await self._call_llm(prompt)
        data = self._parse_json(raw)

        return InterviewBriefing(
            candidate_profile=data.get("candidate_profile", "Candidate analysis complete"),
            key_skills=data.get("key_skills", state.resume_analysis.skills if state.resume_analysis else []),
            experience_highlights=data.get("experience_highlights", []),
            gaps_to_probe=data.get("gaps_to_probe", state.resume_analysis.gaps_vs_jd if state.resume_analysis else []),
            recommended_focus_areas=data.get("recommended_focus_areas", []),
            company_research=state.company_research,
            github_repos=state.github_repos,
            interview_questions_suggestions=data.get("interview_questions_suggestions", []),
            raw_findings=raw[:3000],
        )

    @staticmethod
    def _research_done(state: AgentState) -> bool:
        """Check if research has been completed."""
        analysis = state.resume_analysis
        if not analysis:
            return False
        has_targets = bool(analysis.github_links or analysis.company_mentions or analysis.other_links)
        if not has_targets:
            return True
        researched = len(state.github_repos) + len(state.company_research) + len(state.other_findings)
        return researched >= len(analysis.github_links) + len(analysis.company_mentions) + len(analysis.other_links)

    @staticmethod
    def _has_research_targets(state: AgentState) -> bool:
        if not state.resume_analysis:
            return False
        a = state.resume_analysis
        total_targets = len(a.github_links) + len(a.company_mentions) + len(a.other_links)
        total_researched = len(state.github_repos) + len(state.company_research) + len(state.other_findings)
        return total_researched < total_targets

    async def _call_llm(self, prompt: str) -> str:
        if self.llm_callback:
            return await self.llm_callback(prompt)
        from core.brain import Brain
        brain = Brain()
        return await brain.direct_query(prompt, max_tokens=800, temperature=0.3)

    @staticmethod
    def _parse_json(raw: str) -> dict:
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = "".join(cleaned.split("\n")[1:-1])
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            m = re.search(r"\{.*\}", cleaned, re.DOTALL)
            if m:
                return json.loads(m.group())
            return {}

    async def analyze_log(self, state: AgentState) -> str:
        """Log analysis capability: review the agent logs and provide a summary."""
        log_text = "\n".join(state.log)
        prompt = f"Review the following agent execution log and provide a brief analysis of what happened:\n\n{log_text}"
        return await self._call_llm(prompt)
