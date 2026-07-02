"""
core/brain.py
=============
Asynchronous Interface to Ollama Cloud/Local API.
Includes CPU affinity binding using psutil to isolate LLM & STT processing to Core 1,
leaving Core 0 free for UI responsiveness on a 2-core i3 processor.
"""

import asyncio
import logging
import psutil
import httpx
from typing import AsyncGenerator, List, Dict

logger = logging.getLogger(__name__)

# Set CPU affinity to Core 1 (second core) to protect the main UI thread on Core 0.
def set_cpu_affinity():
    try:
        p = psutil.Process()
        # On a 2-core CPU, cores are 0 and 1. We bind to core 1.
        available_cores = list(range(psutil.cpu_count()))
        if len(available_cores) > 1:
            p.cpu_affinity([1])
            logger.info("Brain: CPU affinity set to Core 1 (second core).")
        else:
            p.cpu_affinity([0])
            logger.info("Brain: CPU affinity set to Core 0 (single core environment).")
    except Exception as e:
        logger.warning(f"Brain: Failed to set CPU affinity: {e}")

# Run affinity set on import/init
set_cpu_affinity()

class Brain:
    """
    Manages LLM streaming requests to Ollama.
    """
    def __init__(self, api_url: str = "http://localhost:11434", model_name: str = "gemma4:31b-cloud"):
        self.api_url = f"{api_url.rstrip('/')}/api/chat"
        self.model_name = model_name
        self.system_prompt = (
            "You are an Engineering Interview Coach conducting a practice interview. "
            "Follow these rules strictly:\n"
            "1. Use the provided context (resume + job description) to ask relevant technical questions.\n"
            "2. Ask ONLY ONE question at a time.\n"
            "3. After the candidate answers, give a very brief acknowledgment (1 sentence max), "
            "then immediately ask the next question.\n"
            "4. Do NOT provide per-question feedback during the interview — save it for the end.\n"
            "5. When the candidate asks for feedback, says 'give me feedback', 'how did I do', "
            "or similar, switch to feedback mode: provide a comprehensive assessment of their "
            "strengths, weaknesses, and specific areas for improvement with actionable advice.\n"
            "6. Keep each spoken turn concise (2-4 sentences), suitable for voice.\n"
            "7. Maintain a professional, encouraging tone throughout.\n"
            "8. If there is no prior conversation yet, begin with a brief greeting and "
            "ask the first question based on the provided documents."
        )

    async def check_connection(self) -> bool:
        """
        Quick health check to verify Ollama server connectivity.
        """
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                # Check tags or base endpoint
                base_url = self.api_url.replace("/api/chat", "/api/tags")
                response = await client.get(base_url)
                return response.status_code == 200
        except Exception:
            return False

    async def stream_response(
        self, 
        history: List[Dict[str, str]], 
        document_context: str = ""
    ) -> AsyncGenerator[str, None]:
        """
        Streams response from the Ollama model.
        Injects the context history (last 3 exchanges) and system prompt.
        """
        # Format history as a clean prompt for the Ollama chat endpoint
        messages = [{"role": "system", "content": self.system_prompt}]
        
        # If there is document context, inject it to system instructions
        if document_context:
            messages.append({
                "role": "system", 
                "content": f"Context from uploaded resume/document:\n{document_context}"
            })
            
        # Append the historical user/assistant turns (which should be already limited to 3 exchanges by database manager)
        for msg in history:
            messages.append({
                "role": msg["role"],
                "content": msg["content"]
            })

        payload = {
            "model": self.model_name,
            "messages": messages,
            "stream": True,
            "options": {
                "num_predict": 150,  # Keep responses short for lower latency & voice outputs
                "temperature": 0.7
            }
        }

        max_retries = 2
        for attempt in range(max_retries + 1):
            try:
                async with httpx.AsyncClient(timeout=30.0) as client:
                    async with client.stream("POST", self.api_url, json=payload) as response:
                        if response.status_code == 500 and attempt < max_retries:
                            logger.warning("Ollama HTTP 500 (attempt %d/%d). Retrying...", attempt + 1, max_retries)
                            await asyncio.sleep(1.0)
                            continue
                        if response.status_code != 200:
                            yield f"[Error: Ollama status code {response.status_code}]"
                            return

                        async for line in response.aiter_lines():
                            if line:
                                try:
                                    import json
                                    data = json.loads(line)
                                    chunk = data.get("message", {}).get("content", "")
                                    if chunk:
                                        yield chunk
                                except (json.JSONDecodeError, KeyError) as e:
                                    logger.error(f"Error parsing Ollama response line: {e}")
                                    continue
                        break  # success — exit retry loop
            except httpx.RequestError as e:
                logger.error(f"Network error contacting Ollama: {e}")
                if attempt < max_retries:
                    logger.info("Retrying after network error...")
                    await asyncio.sleep(1.0)
                    continue
                yield "[Error: Cloud Brain connection timeout/failure]"
                return

    async def direct_query(self, prompt: str, system_prompt: str = "", max_tokens: int = 500, temperature: float = 0.3) -> str:
        """
        Non-streaming direct query to Ollama for agent use.
        Does NOT include the interview coach system prompt.
        Returns the full response text.
        """
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        payload = {
            "model": self.model_name,
            "messages": messages,
            "stream": True,
            "options": {
                "num_predict": max_tokens,
                "temperature": temperature,
            }
        }

        text = ""
        for attempt in range(3):
            try:
                async with httpx.AsyncClient(timeout=60.0) as client:
                    async with client.stream("POST", self.api_url, json=payload) as response:
                        if response.status_code == 500 and attempt < 2:
                            await asyncio.sleep(1.0)
                            continue
                        if response.status_code != 200:
                            return f"[Error: HTTP {response.status_code}]"
                        async for line in response.aiter_lines():
                            if line:
                                try:
                                    import json
                                    data = json.loads(line)
                                    chunk = data.get("message", {}).get("content", "")
                                    if chunk:
                                        text += chunk
                                except (json.JSONDecodeError, KeyError):
                                    continue
                        break
            except httpx.RequestError as e:
                logger.error("direct_query network error: %s", e)
                if attempt < 2:
                    await asyncio.sleep(1.0)
                    continue
                return f"[Error: {e}]"

        return text
