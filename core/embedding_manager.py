"""
core/embedding_manager.py
=========================
Manages document embeddings using Ollama's nomic-embed-text model
and stores/retrieves vectors via ChromaDB (local, in-memory or persistent).

Flow
----
  Upload:  raw text  → chunk (150 words each) → embed via Ollama → upsert in ChromaDB
  Query:   question  → embed via Ollama        → similarity search → top-k chunks returned
           Those chunks are injected as RAG context into the LLM system prompt.

Why Ollama for embeddings?
--------------------------
  nomic-embed-text is already downloaded on the local machine.
  Calling it via the Ollama HTTP API requires ZERO Python GPU/ML packages (no torch, no
  sentence-transformers), saving ~800 MB of venv footprint.
"""

import asyncio
import hashlib
import logging
import re
from typing import Optional

import httpx
import chromadb
from chromadb.config import Settings

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
OLLAMA_BASE_URL   = "http://localhost:11434"
EMBED_MODEL       = "nomic-embed-text"
CHUNK_WORD_LIMIT  = 150   # words per text chunk
TOP_K_RESULTS     = 3     # chunks returned per query


# ---------------------------------------------------------------------------
# EmbeddingManager
# ---------------------------------------------------------------------------
class EmbeddingManager:
    """
    Async wrapper around Ollama embeddings + ChromaDB vector store.
    One ChromaDB collection is shared across all sessions; each document
    chunk is tagged with its `session_id` for filtered retrieval.
    """

    def __init__(
        self,
        ollama_url: str = OLLAMA_BASE_URL,
        embed_model: str = EMBED_MODEL,
        persist_dir: Optional[str] = None,
    ):
        self.ollama_url  = ollama_url.rstrip("/")
        self.embed_model = embed_model

        # ChromaDB client — persistent if persist_dir is given, else in-memory
        if persist_dir:
            self._chroma = chromadb.PersistentClient(
                path=persist_dir,
                settings=Settings(anonymized_telemetry=False),
            )
            logger.info("ChromaDB: persistent store at %s", persist_dir)
        else:
            self._chroma = chromadb.Client(
                Settings(anonymized_telemetry=False)
            )
            logger.info("ChromaDB: in-memory store")

        self._collection = self._chroma.get_or_create_collection(
            name="document_contexts",
            metadata={"hnsw:space": "cosine"},   # cosine similarity
        )
        logger.info("ChromaDB collection ready (%d docs).", self._collection.count())

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def check_embed_model(self) -> bool:
        """Return True if nomic-embed-text is available on the Ollama server."""
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                r = await client.get(f"{self.ollama_url}/api/tags")
                models = [m["name"] for m in r.json().get("models", [])]
                available = any(EMBED_MODEL in m for m in models)
                if not available:
                    logger.warning(
                        "Embedding model '%s' not found in Ollama. "
                        "Run: ollama pull %s", EMBED_MODEL, EMBED_MODEL
                    )
                return available
        except Exception as e:
            logger.error("Could not reach Ollama for embedding check: %s", e)
            return False

    async def add_document(self, session_id: str, raw_text: str) -> int:
        """
        Chunk *raw_text*, embed each chunk via Ollama, and upsert into ChromaDB.

        Parameters
        ----------
        session_id : str   UUID of the current coaching session.
        raw_text   : str   Full extracted text from the uploaded file.

        Returns
        -------
        int   Number of chunks stored.
        """
        # First clear old docs for this session so re-uploads don't duplicate
        self.clear_session(session_id)

        chunks = self._chunk_text(raw_text)
        if not chunks:
            logger.warning("add_document: empty text, nothing to embed.")
            return 0

        logger.info("Embedding %d chunks for session %s…", len(chunks), session_id[:8])

        ids        = []
        embeddings = []
        documents  = []
        metadatas  = []

        for idx, chunk in enumerate(chunks):
            try:
                vec = await self._embed(chunk)
            except Exception as e:
                logger.error("Embedding failed for chunk %d: %s", idx, e)
                continue

            doc_id = hashlib.md5(
                f"{session_id}_{idx}_{chunk[:40]}".encode()
            ).hexdigest()

            ids.append(doc_id)
            embeddings.append(vec)
            documents.append(chunk)
            metadatas.append({"session_id": session_id, "chunk_index": idx})

        if ids:
            self._collection.upsert(
                ids=ids,
                embeddings=embeddings,
                documents=documents,
                metadatas=metadatas,
            )
            logger.info("Stored %d/%d chunks in ChromaDB.", len(ids), len(chunks))

        return len(ids)

    async def query(
        self,
        session_id: str,
        question: str,
        n_results: int = TOP_K_RESULTS,
    ) -> list[str]:
        """
        Embed *question* and return the top-k most relevant document chunks
        from the session's stored vectors.

        Returns
        -------
        list[str]   Relevant text chunks, ordered by similarity (best first).
                    Empty list if no documents have been uploaded for the session.
        """
        # Check that there are docs for this session before querying
        total = self._collection.count()
        if total == 0:
            return []

        try:
            q_vec = await self._embed(question)
        except Exception as e:
            logger.error("Embedding query failed: %s", e)
            return []

        try:
            results = self._collection.query(
                query_embeddings=[q_vec],
                n_results=min(n_results, total),
                where={"session_id": session_id},
            )
            docs = results.get("documents", [[]])[0]
            logger.debug(
                "RAG query for session %s returned %d chunks.", session_id[:8], len(docs)
            )
            return docs
        except Exception as e:
            logger.error("ChromaDB query failed: %s", e)
            return []

    def clear_session(self, session_id: str) -> None:
        """Remove all document chunks belonging to *session_id*."""
        try:
            existing = self._collection.get(where={"session_id": session_id})
            if existing["ids"]:
                self._collection.delete(ids=existing["ids"])
                logger.info(
                    "Cleared %d chunks for session %s.", len(existing["ids"]), session_id[:8]
                )
        except Exception as e:
            logger.warning("clear_session failed: %s", e)

    def total_chunks(self) -> int:
        """Return total number of chunks stored across all sessions."""
        return self._collection.count()

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    async def _embed(self, text: str) -> list[float]:
        """Call Ollama embedding API and return the embedding vector."""
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(
                f"{self.ollama_url}/api/embeddings",
                json={"model": self.embed_model, "prompt": text},
            )
            response.raise_for_status()
            return response.json()["embedding"]

    @staticmethod
    def _chunk_text(text: str, words_per_chunk: int = CHUNK_WORD_LIMIT) -> list[str]:
        """
        Split *text* into overlapping word-window chunks.
        Tries to split on sentence boundaries first; falls back to word count.
        """
        # Collapse whitespace
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            return []

        # Split on sentence boundaries
        sentences = re.split(r"(?<=[.!?])\s+", text)

        chunks   = []
        current  = []
        cur_words = 0

        for sent in sentences:
            w = len(sent.split())
            if cur_words + w > words_per_chunk and current:
                chunks.append(" ".join(current))
                # 20-word overlap for context continuity
                overlap = current[-3:] if len(current) >= 3 else current
                current  = overlap[:]
                cur_words = sum(len(s.split()) for s in current)
            current.append(sent)
            cur_words += w

        if current:
            chunks.append(" ".join(current))

        return chunks
