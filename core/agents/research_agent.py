"""
core/agents/research_agent.py
=============================
Research Agent that uses GitHub API and web fetching to investigate
companies, repositories, and links extracted from the resume.
"""

from __future__ import annotations
import logging
import re
from typing import Any, Optional

from core.agents.models import (
    AgentState,
    CompanyResearch,
    GitHubRepoInfo,
    ResearchFinding,
)
from core.agents.mcp_manager import ToolManager

logger = logging.getLogger(__name__)

RESEARCH_PROMPT = """You are a Research Analyst agent. Based on the following research data about a candidate's background, provide a concise analysis.

Research Data:
{research_data}

Provide your analysis as JSON:
{{
  "company_assessment": "Brief assessment of the company and its relevance",
  "repo_quality_notes": "Assessment of code quality and project complexity from repos",
  "interesting_findings": ["finding1", "finding2"],
  "suggested_interview_focus": ["area1", "area2"]
}}
Return ONLY valid JSON."""


class ResearchAgent:
    def __init__(self, llm_callback=None, progress_callback=None):
        self.llm_callback = llm_callback
        self.progress_callback = progress_callback
        self.tools = ToolManager()

    async def run(self, state: AgentState) -> tuple[str, AgentState]:
        if self.progress_callback:
            self.progress_callback("researching")

        analysis = state.resume_analysis
        if not analysis:
            state.log.append("Research: no analysis available, nothing to research")
            return "supervisor", state

        # ── Research GitHub repos ────────────────────────────────────
        already_researched_repos = {r.name for r in state.github_repos}
        already_researched_companies = {c.name for c in state.company_research}
        already_researched_links = {f.source for f in state.other_findings}

        for link in analysis.github_links:
            repo_name = self._extract_github_repo(link)
            if not repo_name or repo_name in already_researched_repos:
                continue
            try:
                info = await self.tools.github_get_repo(repo_name)
                if "error" not in info:
                    readme = await self.tools.github_get_readme(repo_name)
                    repo = GitHubRepoInfo(
                        name=info.get("name", repo_name),
                        url=info.get("url", link),
                        description=info.get("description", ""),
                        stars=info.get("stars", 0),
                        language=info.get("language"),
                        topics=info.get("topics", []),
                        readme_summary=readme[:500] if readme else None,
                        tech_quality_notes=self._assess_quality(info, readme),
                    )
                    state.github_repos.append(repo)
                    state.log.append(f"Research: analyzed repo {repo_name} ({repo.stars} stars)")
                else:
                    state.log.append(f"Research: could not fetch repo {repo_name}: {info.get('error')}")
                    # Track failure so it counts toward _research_done
                    state.github_repos.append(GitHubRepoInfo(
                        name=repo_name, url=link,
                        tech_quality_notes=f"Failed: {info.get('error')}",
                    ))
            except Exception as e:
                logger.warning("Research: failed to analyze repo %s: %s", repo_name, e)
                state.log.append(f"Research: error analyzing {repo_name}")
                state.github_repos.append(GitHubRepoInfo(
                    name=repo_name, url=link,
                    tech_quality_notes=f"Error: {e}",
                ))

        # ── Research companies ───────────────────────────────────────
        for company in analysis.company_mentions:
            if company in already_researched_companies:
                continue
            try:
                company_lower = company.lower().replace(" ", "")
                search_urls = [
                    f"https://{company_lower}.com",
                    f"https://www.{company_lower}.com",
                ]
                text = ""
                for url in search_urls:
                    text = await self.tools.web_fetch_text(url, max_chars=2000)
                    if text and "[HTTP" not in text and "[Error" not in text:
                        break
                    text = ""

                cr = CompanyResearch(
                    name=company,
                    website=search_urls[0],
                    description=text[:500] if text else None,
                )
                state.company_research.append(cr)
                state.log.append(f"Research: researched company {company}")
            except Exception as e:
                logger.warning("Research: failed to research company %s: %s", company, e)

        # ── Research other links ─────────────────────────────────────
        for link in analysis.other_links:
            if link in already_researched_links:
                continue
            try:
                page = await self.tools.web_fetch_structured(link)
                finding = ResearchFinding(
                    source=link,
                    content=page.get("text", ""),
                    summary=page.get("title", ""),
                )
                state.other_findings.append(finding)
                state.log.append(f"Research: fetched link {link}")
            except Exception as e:
                logger.warning("Research: failed to fetch link %s: %s", link, e)

        # ── Generate analysis via LLM ────────────────────────────────
        research_data = self._format_research_data(state)
        try:
            raw = await self._call_llm(RESEARCH_PROMPT.format(research_data=research_data))
            insights = self._parse_insights(raw)
            state.log.append(f"Research: LLM analysis complete - {len(insights.get('interesting_findings', []))} findings")
        except Exception as e:
            logger.error("ResearchAgent LLM analysis failed: %s", e)
            state.log.append(f"Research: LLM analysis error - {e}")

        return "supervisor", state

    # ── Helpers ──────────────────────────────────────────────────────

    @staticmethod
    def _extract_github_repo(link: str) -> Optional[str]:
        m = re.search(r"github\.com/([^/\s]+/[^/\s?#]+)", link)
        return m.group(1).rstrip("/") if m else None

    @staticmethod
    def _assess_quality(info: dict, readme: str) -> str:
        notes = []
        stars = info.get("stars", 0)
        if info.get("language"):
            notes.append(f"Language: {info['language']}")
        if stars >= 100:
            notes.append("Well-starred project")
        elif stars >= 10:
            notes.append("Moderately starred")
        else:
            notes.append("Small/niche project")
        if info.get("description"):
            notes.append(f"Purpose: {info['description']}")
        if readme and len(readme) > 200:
            notes.append("Has detailed README")
        return "; ".join(notes)

    def _format_research_data(self, state: AgentState) -> str:
        parts = []
        if state.github_repos:
            parts.append("=== GITHUB REPOS ===")
            for r in state.github_repos:
                parts.append(f"- {r.name} ({r.language}, {r.stars} stars): {r.description}")
                if r.tech_quality_notes:
                    parts.append(f"  Quality: {r.tech_quality_notes}")
        if state.company_research:
            parts.append("=== COMPANIES ===")
            for c in state.company_research:
                parts.append(f"- {c.name}: {c.description or 'No info'}")
        if state.other_findings:
            parts.append("=== OTHER LINKS ===")
            for f in state.other_findings:
                parts.append(f"- {f.source}: {f.summary or f.content[:100]}")
        return "\n".join(parts) or "No research data available."

    async def _call_llm(self, prompt: str) -> str:
        if self.llm_callback:
            return await self.llm_callback(prompt)
        from core.brain import Brain
        brain = Brain()
        return await brain.direct_query(prompt, max_tokens=800, temperature=0.3)

    @staticmethod
    def _parse_insights(raw: str) -> dict:
        import json
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = "".join(cleaned.split("\n")[1:-1])
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            import re
            m = re.search(r"\{.*\}", cleaned, re.DOTALL)
            if m:
                return json.loads(m.group())
            return {}
