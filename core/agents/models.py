from __future__ import annotations
from typing import Optional
from pydantic import BaseModel, Field


class ExtractedEntity(BaseModel):
    type: str = Field(description="Type: skill, company, github_url, link, education, project")
    value: str
    context: str = ""


class ResumeAnalysis(BaseModel):
    skills: list[str] = Field(default_factory=list)
    experience_years: Optional[float] = None
    education: list[str] = Field(default_factory=list)
    projects: list[str] = Field(default_factory=list)
    github_links: list[str] = Field(default_factory=list)
    company_mentions: list[str] = Field(default_factory=list)
    other_links: list[str] = Field(default_factory=list)
    key_strengths: list[str] = Field(default_factory=list)
    gaps_vs_jd: list[str] = Field(default_factory=list)
    raw_entities: list[ExtractedEntity] = Field(default_factory=list)


class ResearchFinding(BaseModel):
    source: str
    content: str
    summary: str = ""


class CompanyResearch(BaseModel):
    name: str
    website: Optional[str] = None
    description: Optional[str] = None
    tech_stack: list[str] = Field(default_factory=list)
    products: list[str] = Field(default_factory=list)
    funding_stage: Optional[str] = None
    recent_news: list[str] = Field(default_factory=list)


class GitHubRepoInfo(BaseModel):
    name: str
    url: str
    description: Optional[str] = None
    stars: int = 0
    language: Optional[str] = None
    topics: list[str] = Field(default_factory=list)
    readme_summary: Optional[str] = None
    tech_quality_notes: str = ""


class InterviewBriefing(BaseModel):
    candidate_profile: str = Field(description="Summary of the candidate")
    key_skills: list[str] = Field(default_factory=list)
    experience_highlights: list[str] = Field(default_factory=list)
    gaps_to_probe: list[str] = Field(default_factory=list)
    recommended_focus_areas: list[str] = Field(default_factory=list)
    company_research: list[CompanyResearch] = Field(default_factory=list)
    github_repos: list[GitHubRepoInfo] = Field(default_factory=list)
    interview_questions_suggestions: list[str] = Field(default_factory=list)
    raw_findings: str = ""


class AgentState(BaseModel):
    resume_text: str = ""
    job_description_text: str = ""
    merged_doc_text: str = ""

    resume_analysis: Optional[ResumeAnalysis] = None
    company_research: list[CompanyResearch] = Field(default_factory=list)
    github_repos: list[GitHubRepoInfo] = Field(default_factory=list)
    other_findings: list[ResearchFinding] = Field(default_factory=list)

    briefing: Optional[InterviewBriefing] = None
    error: Optional[str] = None
    log: list[str] = Field(default_factory=list)
    next_agent: str = "supervisor"
    analysis_retries: int = 0
