"""
core/agents/mcp_manager.py
==========================
Tool manager providing GitHub API and web fetching capabilities to agents.
Replaces external MCP servers with direct HTTP calls using httpx.

Tools provided:
  - github_get_repo(name)        — Fetch repository metadata
  - github_get_readme(name)      — Fetch repository README
  - github_list_commits(name)    — List recent commits
  - github_search_repositories(q)— Search GitHub repos
  - web_fetch_text(url)          — Fetch and extract text from a URL
  - web_fetch_structured(url)    — Fetch a page and extract structured info
"""

from __future__ import annotations
import concurrent.futures
import json
import logging
import re
from typing import Optional
from urllib.parse import unquote

import httpx

logger = logging.getLogger(__name__)

GITHUB_API_BASE = "https://api.github.com"
USER_AGENT = "InterviewCoach/1.0"


class ToolManager:
    def __init__(self):
        self._http = httpx.Client(timeout=15.0, follow_redirects=True, verify=False)
        self._executor = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="tools")

    def close(self):
        self._http.close()
        self._executor.shutdown(wait=False)

    # ── GitHub Tools ────────────────────────────────────────────────

    async def github_get_repo(self, full_name: str) -> dict:
        """Fetch repository metadata. full_name: 'owner/repo'."""
        try:
            url = f"{GITHUB_API_BASE}/repos/{full_name}"
            resp = await self._async_get(url)
            if resp.status_code == 200:
                data = resp.json()
                return {
                    "name": data.get("full_name", full_name),
                    "description": data.get("description", ""),
                    "stars": data.get("stargazers_count", 0),
                    "language": data.get("language", ""),
                    "topics": data.get("topics", []),
                    "url": data.get("html_url", ""),
                }
            else:
                logger.warning("GitHub API returned %d for repo %s", resp.status_code, full_name)
                return {"error": f"HTTP {resp.status_code}", "name": full_name}
        except Exception as e:
            logger.error("github_get_repo(%s) failed: %s", full_name, e)
            return {"error": str(e), "name": full_name}

    async def github_get_readme(self, full_name: str) -> str:
        """Fetch and return the README content (decoded from base64 if needed)."""
        try:
            url = f"{GITHUB_API_BASE}/repos/{full_name}/readme"
            resp = await self._async_get(url)
            if resp.status_code == 200:
                data = resp.json()
                content = data.get("content", "")
                import base64
                try:
                    decoded = base64.b64decode(content).decode("utf-8", errors="replace")
                    return decoded[:3000]
                except Exception:
                    return content[:3000]
            return ""
        except Exception as e:
            logger.error("github_get_readme(%s) failed: %s", full_name, e)
            return ""

    async def github_list_commits(self, full_name: str, limit: int = 5) -> list[dict]:
        """List recent commits."""
        try:
            url = f"{GITHUB_API_BASE}/repos/{full_name}/commits?per_page={limit}"
            resp = await self._async_get(url)
            if resp.status_code == 200:
                commits = []
                for c in resp.json():
                    commits.append({
                        "sha": c.get("sha", "")[:8],
                        "message": c.get("commit", {}).get("message", "").split("\n")[0],
                        "author": c.get("commit", {}).get("author", {}).get("name", ""),
                        "date": c.get("commit", {}).get("author", {}).get("date", ""),
                    })
                return commits
            return []
        except Exception as e:
            logger.error("github_list_commits(%s) failed: %s", full_name, e)
            return []

    async def github_search_repositories(self, query: str, limit: int = 5) -> list[dict]:
        """Search GitHub repositories."""
        try:
            url = f"{GITHUB_API_BASE}/search/repositories?q={query}&per_page={limit}"
            resp = await self._async_get(url)
            if resp.status_code == 200:
                items = resp.json().get("items", [])
                return [
                    {
                        "name": item.get("full_name"),
                        "description": item.get("description", ""),
                        "stars": item.get("stargazers_count", 0),
                        "language": item.get("language", ""),
                        "url": item.get("html_url", ""),
                    }
                    for item in items
                ]
            return []
        except Exception as e:
            logger.error("github_search_repositories(%s) failed: %s", query, e)
            return []

    # ── Job Search (SimplyHired) ────────────────────────────────────

    async def search_jobs(self, what: str, where: str = "") -> list[dict]:
        """Search SimplyHired for jobs matching query. Returns list of job dicts."""
        base = "https://www.simplyhired.com/search"
        params = f"?q={what.replace(' ', '+')}"
        if where:
            params += f"&l={where.replace(' ', '+')}"
        url = base + params
        try:
            resp = await self._async_get(url)
            if resp.status_code != 200:
                logger.warning("SimplyHired returned %d", resp.status_code)
                return []
            html = resp.text
            match = re.search(
                r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>',
                html, re.DOTALL
            )
            if not match:
                logger.warning("No __NEXT_DATA__ in SimplyHired page")
                return []
            data = json.loads(match.group(1))
            jobs = data.get("props", {}).get("pageProps", {}).get("jobs", [])
            results = []
            for job in jobs:
                encoded = job.get("encodedUrl", "")
                if encoded.startswith("%2F"):
                    bot_url = "https://www.simplyhired.com" + unquote(
                        encoded.split("%3F")[0]  # strip tracking params
                    )
                else:
                    bot_url = "https://www.simplyhired.com" + job.get("botUrl", "")
                results.append({
                    "title": job.get("title", ""),
                    "company": job.get("company", ""),
                    "location": job.get("location", ""),
                    "snippet": job.get("snippet", ""),
                    "salary": job.get("salaryInfo", ""),
                    "job_type": ", ".join(job.get("jobTypes", [])),
                    "remote": ", ".join(job.get("remoteAttributes", [])),
                    "requirements": job.get("requirements", []),
                    "rating": job.get("companyRating", 0),
                    "url": bot_url,
                    "source": "simplyhired",
                })
            return results
        except Exception as e:
            logger.error("search_jobs failed: %s", e)
            return []

    async def get_job_details(self, url: str) -> dict:
        """Fetch full job description from a SimplyHired job page."""
        try:
            resp = await self._async_get(url)
            if resp.status_code != 200:
                return {"error": f"HTTP {resp.status_code}", "url": url}
            html = resp.text
            job_data = {"url": url}
            # Extract JSON-LD
            ld = re.search(
                r'<script type="application/ld\+json"[^>]*>(.*?)</script>',
                html, re.DOTALL
            )
            if ld:
                try:
                    parsed = json.loads(ld.group(1))
                    if isinstance(parsed, dict) and parsed.get("@type") == "JobPosting":
                        job_data["description"] = parsed.get("description", "")
                        job_data["title"] = parsed.get("title", "")
                        job_data["date_posted"] = parsed.get("datePosted", "")
                        job_data["employment_type"] = parsed.get("employmentType", "")
                        job_data["identifier"] = parsed.get("identifier", "")
                except json.JSONDecodeError:
                    pass
            # Extract from __NEXT_DATA__ as fallback
            if "description" not in job_data:
                match = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.DOTALL)
                if match:
                    data = json.loads(match.group(1))
                    props = data.get("props", {}).get("pageProps", {})
                    job_data["description"] = props.get("jobDescriptionHtml", "")
                    job_data["title"] = props.get("jobTitle", job_data.get("title", ""))
            # Clean description
            desc = job_data.get("description", "")
            if desc:
                desc = re.sub(r"<[^>]+>", "\n", desc)
                desc = re.sub(r"\n\s*\n", "\n", desc).strip()
                job_data["description"] = desc
            return job_data
        except Exception as e:
            logger.error("get_job_details(%s) failed: %s", url, e)
            return {"error": str(e), "url": url}

    # ── Web Tools ───────────────────────────────────────────────────

    async def web_fetch_text(self, url: str, max_chars: int = 5000) -> str:
        """Fetch a URL and return its visible text content."""
        try:
            resp = await self._async_get(url)
            if resp.status_code == 200:
                text = self._html_to_text(resp.text)
                return text[:max_chars]
            return f"[HTTP {resp.status_code}]"
        except Exception as e:
            logger.error("web_fetch_text(%s) failed: %s", url, e)
            return f"[Error: {e}]"

    async def web_fetch_structured(self, url: str) -> dict:
        """Fetch a page and extract structured info (title, meta description, headings, links)."""
        try:
            resp = await self._async_get(url)
            if resp.status_code != 200:
                return {"error": f"HTTP {resp.status_code}", "url": url}

            html = resp.text
            title = self._extract_title(html)
            meta_desc = self._extract_meta_description(html)
            text = self._html_to_text(html)[:4000]
            links = self._extract_links(html, url)[:20]

            return {
                "url": url,
                "title": title,
                "description": meta_desc,
                "text": text,
                "links": links,
            }
        except Exception as e:
            logger.error("web_fetch_structured(%s) failed: %s", url, e)
            return {"error": str(e), "url": url}

    # ── Internals ───────────────────────────────────────────────────

    @staticmethod
    def _normalize_url(url: str) -> str:
        url = url.strip()
        if not url:
            return url
        if url.startswith("//"):
            url = "https:" + url
        elif "://" not in url:
            url = "https://" + url
        return url

    async def _async_get(self, url: str) -> httpx.Response:
        """Run a synchronous httpx GET in a thread to keep asyncio compatibility."""
        import asyncio
        loop = asyncio.get_running_loop()
        url = self._normalize_url(url)
        return await loop.run_in_executor(self._executor, lambda: self._http.get(url, headers={"User-Agent": USER_AGENT}))

    @staticmethod
    def _html_to_text(html: str) -> str:
        """Crude HTML-to-text extraction."""
        text = re.sub(r"<script[^>]*>.*?</script>", "", html, flags=re.DOTALL | re.IGNORECASE)
        text = re.sub(r"<style[^>]*>.*?</style>", "", text, flags=re.DOTALL | re.IGNORECASE)
        text = re.sub(r"<[^>]+>", " ", text)
        text = re.sub(r"\s+", " ", text).strip()
        text = re.sub(r"\n\s*\n", "\n", text)
        return text

    @staticmethod
    def _extract_title(html: str) -> str:
        m = re.search(r"<title[^>]*>(.*?)</title>", html, re.DOTALL | re.IGNORECASE)
        return m.group(1).strip() if m else ""

    @staticmethod
    def _extract_meta_description(html: str) -> str:
        m = re.search(r'<meta\s+name=["\']description["\']\s+content=["\'](.*?)["\']', html, re.IGNORECASE)
        if not m:
            m = re.search(r'<meta\s+property=["\']og:description["\']\s+content=["\'](.*?)["\']', html, re.IGNORECASE)
        return m.group(1).strip() if m else ""

    @staticmethod
    def _extract_links(html: str, base_url: str) -> list[str]:
        from urllib.parse import urljoin
        links = re.findall(r'href=["\'](https?://[^"\']+)["\']', html)
        return links[:20]
