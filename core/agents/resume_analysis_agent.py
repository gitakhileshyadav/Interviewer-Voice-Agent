"""
core/agents/resume_analysis_agent.py
====================================
Resume & Job Description Analysis Agent.
Uses the LLM (via Brain/Ollama) to deeply analyze uploaded documents,
extracting skills, experience, education, projects, GitHub links,
company names, and gaps between the resume and job description.
"""

from __future__ import annotations
import json
import logging
import re
from typing import Any, Optional

from core.agents.models import AgentState, ResumeAnalysis, ExtractedEntity

logger = logging.getLogger(__name__)

ANALYSIS_PROMPT = """You are a Senior Technical Recruiter agent. Analyze the following documents and extract structured information.

Documents:
{merged_text}

Extract and return ONLY valid JSON with these fields:
{{
  "skills": ["skill1", "skill2", ...],
  "experience_years": <number or null>,
  "education": ["degree/institution", ...],
  "projects": ["project name - brief description", ...],
  "github_links": ["full GitHub URLs found", ...],
  "company_mentions": ["company names mentioned", ...],
  "other_links": ["other URLs found", ...],
  "key_strengths": ["strength1", ...],
  "gaps_vs_jd": ["gap between resume and job description", ...],
  "raw_entities": [
    {{"type": "skill|company|github_url|link|education|project", "value": "...", "context": "..."}}
  ]
}}

Be thorough and precise. For gaps_vs_jd, identify skills or experience mentioned in the job description but missing or weak in the resume. For key_strengths, identify standout qualifications.
Return ONLY the JSON, no preamble."""


class ResumeAnalysisAgent:
    def __init__(self, llm_callback=None, progress_callback=None):
        self.llm_callback = llm_callback
        self.progress_callback = progress_callback

    async def run(self, state: AgentState) -> tuple[str, AgentState]:
        if self.progress_callback:
            self.progress_callback("analyzing_resume")

        state.analysis_retries += 1

        merged = state.merged_doc_text or f"{state.resume_text}\n\n{state.job_description_text}"
        prompt = ANALYSIS_PROMPT.format(merged_text=merged[:8000])

        try:
            raw = await self._call_llm(prompt)
            analysis = self._parse_analysis(raw)
            state.resume_analysis = analysis
            state.log.append(f"ResumeAnalysis: extracted {len(analysis.skills)} skills, "
                             f"{len(analysis.github_links)} GitHub links, "
                             f"{len(analysis.company_mentions)} company mentions")
        except Exception as e:
            logger.error("ResumeAnalysisAgent failed (attempt %d/3): %s", state.analysis_retries, e)
            state.log.append(f"ResumeAnalysis: ERROR (attempt {state.analysis_retries}/3) - {e}")

        return "supervisor", state

    async def _call_llm(self, prompt: str) -> str:
        if self.llm_callback:
            return await self.llm_callback(prompt)
        from core.brain import Brain
        brain = Brain()
        try:
            return await brain.direct_query(prompt, max_tokens=1500, temperature=0.3)
        except Exception as e:
            logger.error("LLM call failed: %s", e)
            raise

    @staticmethod
    def _parse_analysis(raw: str) -> ResumeAnalysis:
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.split("\n", 1)[-1]
            cleaned = cleaned.rsplit("```", 1)[0]
            # Remove any leading language-identifier line (e.g. "json")
            cleaned = re.sub(r'^\w+\n', '', cleaned)
        cleaned = ResumeAnalysisAgent._clean_json(cleaned)
        try:
            data = json.loads(cleaned)
        except json.JSONDecodeError:
            # Fallback 1: brace-depth matching
            data = ResumeAnalysisAgent._extract_json_braces(cleaned)
            if data is None:
                # Fallback 2: greedy regex for {...} block
                m = re.search(r'\{.*\}', cleaned, re.DOTALL)
                if m:
                    candidate = ResumeAnalysisAgent._clean_json(m.group())
                    try:
                        data = json.loads(candidate)
                    except json.JSONDecodeError:
                        data = None
            if data is None:
                logger.warning("Could not parse LLM output as JSON; using defaults. Raw[:500]=%s", raw[:500])
                data = {}

        entities = []
        for e in data.get("raw_entities", []):
            entities.append(ExtractedEntity(**e))

        return ResumeAnalysis(
            skills=data.get("skills", []),
            experience_years=data.get("experience_years"),
            education=data.get("education", []),
            projects=data.get("projects", []),
            github_links=data.get("github_links", []),
            company_mentions=data.get("company_mentions", []),
            other_links=data.get("other_links", []),
            key_strengths=data.get("key_strengths", []),
            gaps_vs_jd=data.get("gaps_vs_jd", []),
            raw_entities=entities,
        )

    @staticmethod
    def _extract_json_braces(text: str) -> dict | None:
        """Brace-depth matching to extract a JSON object from text."""
        brace_depth = 0
        start = -1
        for i, c in enumerate(text):
            if c == '{':
                if start == -1:
                    start = i
                brace_depth += 1
            elif c == '}':
                brace_depth -= 1
                if brace_depth == 0 and start != -1:
                    candidate = text[start:i+1]
                    candidate = ResumeAnalysisAgent._clean_json(candidate)
                    try:
                        return json.loads(candidate)
                    except json.JSONDecodeError:
                        start = -1
        return None

    @staticmethod
    def _clean_json(text: str) -> str:
        """Fix common JSON formatting issues from LLM output."""
        text = re.sub(r',\s*([\]}])', r'\1', text)
        text = re.sub(r"(?<!\\)'", '"', text)
        text = re.sub(r'[\x00-\x08\x0B\x0C\x0E-\x1F]', '', text)
        return text.strip()
