from .graph import ResearchGraph

async def run_research_pipeline(
    resume_text: str,
    job_description_text: str,
    llm_callback=None,
    progress_callback=None,
):
    graph = ResearchGraph(llm_callback=llm_callback, progress_callback=progress_callback)
    return await graph.run(resume_text, job_description_text)
