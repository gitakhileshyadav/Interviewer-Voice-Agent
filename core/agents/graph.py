"""
core/agents/graph.py
====================
Lightweight graph engine (LangGraph-compatible API) for orchestrating
multi-agent research pipelines. Uses asyncio for concurrent execution
and supports conditional routing between nodes.

Usage:
    from core.agents.graph import StateGraph, NodeResult

    graph = StateGraph(AgentState)
    graph.add_node("analyze", analyze_fn)
    graph.add_node("research", research_fn)
    graph.add_conditional_edges("analyze", router_fn, {"research": "research", "done": "__end__"})
    graph.set_entry_point("analyze")
    result = await graph.arun(initial_state)
"""

from __future__ import annotations
import asyncio
import logging
from typing import Any, Awaitable, Callable, Optional

logger = logging.getLogger(__name__)

END = "__end__"


class StateGraph:
    def __init__(self, state_type: type):
        self.state_type = state_type
        self.nodes: dict[str, Callable] = {}
        self.edges: dict[str, str] = {}
        self.conditional_edges: dict[str, tuple[Callable, dict[str, str]]] = {}
        self.entry_point: Optional[str] = None

    def add_node(self, name: str, fn: Callable[[Any], Awaitable[tuple[str, Any]]]):
        self.nodes[name] = fn

    def add_edge(self, source: str, target: str):
        self.edges[source] = target

    def add_conditional_edges(self, source: str, router: Callable[[Any], Awaitable[str]], mapping: dict[str, str]):
        self.conditional_edges[source] = (router, mapping)

    def set_entry_point(self, name: str):
        self.entry_point = name

    async def arun(self, initial_state: Any) -> Any:
        if not self.entry_point:
            raise ValueError("entry_point not set")

        current = self.entry_point
        state = initial_state

        while current != END:
            if current not in self.nodes:
                raise ValueError(f"Unknown node: {current}")

            fn = self.nodes[current]
            logger.info("Graph: entering node '%s'", current)
            next_node, state = await fn(state)

            # Determine next node
            if next_node:
                current = next_node
            elif current in self.conditional_edges:
                router, mapping = self.conditional_edges[current]
                route = await router(state)
                current = mapping.get(route, END)
            elif current in self.edges:
                current = self.edges[current]
            else:
                current = END

        return state


class ResearchGraph:
    """Top-level graph that wires together all research agents."""

    def __init__(self, llm_callback=None, progress_callback=None):
        from core.agents.supervisor_agent import SupervisorAgent
        from core.agents.resume_analysis_agent import ResumeAnalysisAgent
        from core.agents.research_agent import ResearchAgent
        from core.agents.models import AgentState

        self.state_type = AgentState
        self.llm_callback = llm_callback
        self.progress_callback = progress_callback

        self.supervisor = SupervisorAgent(llm_callback=llm_callback, progress_callback=progress_callback)
        self.analyzer = ResumeAnalysisAgent(llm_callback=llm_callback, progress_callback=progress_callback)
        self.researcher = ResearchAgent(llm_callback=llm_callback, progress_callback=progress_callback)

    async def run(self, resume_text: str, job_description_text: str) -> AgentState:
        graph = StateGraph(self.state_type)

        graph.add_node("supervisor", self.supervisor.run)
        graph.add_node("resume_analysis", self.analyzer.run)
        graph.add_node("research", self.researcher.run)

        graph.set_entry_point("supervisor")

        graph.add_conditional_edges(
            "supervisor",
            self.supervisor.route,
            {
                "resume_analysis": "resume_analysis",
                "research": "research",
                "compile": "__end__",
            },
        )

        graph.add_edge("resume_analysis", "supervisor")
        graph.add_edge("research", "supervisor")

        initial = self.state_type(
            resume_text=resume_text,
            job_description_text=job_description_text,
            merged_doc_text=f"RESUME:\n{resume_text}\n\nJOB DESCRIPTION:\n{job_description_text}",
        )

        result = await graph.arun(initial)

        if self.progress_callback:
            self.progress_callback("complete")

        return result
