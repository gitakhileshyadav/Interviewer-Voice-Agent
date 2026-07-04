"""
core/orchestrator.py
====================
The main controller orchestrating Database, STT, LLM Streaming, TTS, and UI events.
Runs the asyncio event loop on a background thread while providing thread-safe callbacks
to the CustomTkinter UI.
"""

import asyncio
import threading
import logging
import re
import time
from pathlib import Path
from typing import Optional
from database_manager import DatabaseManager
from core.brain import Brain
from core.groq_stt_engine import GroqSTTEngine
from core.tts_engine import TTSEngine
from core.filler import FillerPlayer
from core.embedding_manager import EmbeddingManager
from core.agents import run_research_pipeline
from core.session_state import SessionState

logger = logging.getLogger(__name__)

class Orchestrator:
    def __init__(self, ui_update_callback):
        """
        ui_update_callback: Callable to send UI update events (e.g. status changes, new messages)
        """
        self.ui_update = ui_update_callback
        
        # Core engines
        self.db = DatabaseManager()
        self.brain = Brain()
        self.stt = GroqSTTEngine(
            app_state_callback=self.get_app_state,
            error_callback=lambda msg: self.ui_update("add_system_message", f"[{msg}]"),
        )
        self.tts = TTSEngine(error_callback=lambda msg: self.ui_update("add_system_message", f"[{msg}]"))
        self.filler = FillerPlayer()
        self.embedder = EmbeddingManager(
            persist_dir=str(Path(__file__).parent.parent / "data" / "chroma")
        )
        
        # State management
        self.state = "IDLE"  # IDLE, DOCUMENTS_READY, RESEARCHING, INTERVIEW_ACTIVE, RECORDING, THINKING, SPEAKING, FEEDBACK
        self.current_session_id = None
        self.document_context = ""
        self.documents_loaded = False
        self.interview_active = False
        self.total_interview_seconds = 1800  # 30 minutes default
        self.interview_start_time = 0.0
        self.research_briefing = ""  # Compiled briefing from multi-agent research
        
        # Queue for UI thread updates
        self.loop = None
        self.async_thread = None
        
        # Set up callbacks on engines
        self.stt.set_interrupted_callback(self.trigger_interrupt)
        self.stt.set_speech_callback(self.on_user_speech)
        self.stt.set_speech_start_callback(self.on_speech_start)
        self.stt.set_silence_timeout_callback(self.on_silence_timeout)
        
        # Active text streaming task
        self.stream_task = None

    def start(self):
        """Starts the background asyncio event loop thread."""
        self.async_thread = threading.Thread(target=self._run_async_loop, daemon=True)
        self.async_thread.start()

    def _run_async_loop(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        
        try:
            # Connect Database
            self.loop.run_until_complete(self.db.connect())

            # Wire up SessionState singleton so CoachWindow etc. can access DB + Brain
            ss = SessionState()
            ss.db = self.db
            ss.brain = self.brain
            ss.embedder = self.embedder
            
            # Start STT run loop as a background task
            self.loop.create_task(self.stt.run())
            
            # Verify engines status (includes embed model check)
            self.loop.create_task(self.check_engines_status())
            

            
        except Exception as e:
            logger.error("Async loop setup failed: %s", e, exc_info=True)
            self.ui_update("add_system_message", f"[Setup error: {e}]")
        
        self.loop.run_forever()

    def get_app_state(self) -> str:
        return self.state

    def set_app_state(self, new_state: str):
        self.state = new_state
        self.ui_update("state_change", new_state)

    async def check_engines_status(self):
        """Check status of Cloud brain and offline engines."""
        cloud_connected = await self.brain.check_connection()
        embed_available = await self.embedder.check_embed_model()
        self.ui_update("status", {
            "cloud": "Connected" if cloud_connected else "Disconnected",
            "stt": "Groq API",
            "tts": "Ready" if self.tts.is_piper_ready() else "Error",
            "embed": "Ready" if embed_available else "Unavailable"
        })

    def on_speech_start(self):
        """Called immediately when user starts talking."""
        self.set_app_state("RECORDING")

    def on_silence_timeout(self):
        """Called when the user has been silent for ~3s during LISTENING state.
        Prompts the coach to say something encouraging or ask the next question."""
        # Only prompt during an active interview or after initial greeting
        if self.state not in ("LISTENING",):
            return
        if self.interview_active:
            # Inform the user they're being prompted
            self.ui_update("add_system_message", "[You've been silent — prompting...]")
            # Feed a gentle nudge to the LLM pipeline
            self.run_coroutine(self._process_llm_pipeline(
                "(The candidate is silent. Offer encouragement or ask the next question.)"
            ))

    # ------------------------------------------------------------------
    # Interview Flow
    # ------------------------------------------------------------------
    def start_interview(self):
        """Begin the timed interview session."""
        self.run_coroutine(self._begin_interview())

    def stop_interview(self):
        """End the interview session immediately (mic off, back to ready)."""
        if not self.interview_active:
            return
        self.interview_active = False
        self.stt.pause()
        self.tts.stop()
        if self.stream_task:
            self.stream_task.cancel()
        state = "DOCUMENTS_READY" if self.documents_loaded else "IDLE"
        self.set_app_state(state)
        self.ui_update("add_system_message", "[Interview ended by user]")
        self.ui_update("stop_interview", None)

    async def _begin_interview(self):
        try:
            if not self.current_session_id:
                self.current_session_id = await self.db.create_session("Interview Session")
                sessions = await self.db.get_last_three_sessions()
                self.ui_update("sessions_refresh", sessions)
            self.interview_active = True
            self.interview_start_time = time.time()
            self.stt.resume()
            self.set_app_state("THINKING")
            self.ui_update("interview_start", {"total_seconds": self.total_interview_seconds})

            # Start the background timer loop
            asyncio.create_task(self._timer_loop())

            self.ui_update("add_system_message",
                f"[Interview started — {self.total_interview_seconds // 60} min timer]")

            # Retrieve document context from ChromaDB
            try:
                chunks = await self.embedder.query(
                    self.current_session_id,
                    "Generate the first interview question based on the resume and job description",
                )
                rag_context = "\n\n".join(chunks) if chunks else self.document_context
                # Append multi-agent research briefing if available
                if self.research_briefing:
                    rag_context += f"\n\n[Research Briefing]\n{self.research_briefing}"
                self.document_context = rag_context
            except Exception as e:
                logger.warning("RAG query for first question failed: %s", e)

            # Capture the first question from the LLM
            self.stream_task = asyncio.create_task(
                self._stream_llm_response(await self.db.get_context_window(self.current_session_id, exchange_count=0))
            )
        except Exception as e:
            logger.error("Failed to start interview: %s", e, exc_info=True)
            self.ui_update("add_system_message", f"[Error starting interview: {e}]")
            self.interview_active = False
            self.set_app_state("LISTENING")

    async def _timer_loop(self):
        """Send remaining seconds to the UI every second; auto-end when time expires."""
        while self.interview_active:
            elapsed = time.time() - self.interview_start_time
            remaining = max(0, self.total_interview_seconds - int(elapsed))
            self.ui_update("timer_tick", remaining)
            if remaining <= 0:
                self.interview_active = False
                self.stt.pause()
                self.ui_update("timer_expired", None)
                self.ui_update("add_system_message", "[Time's up — requesting feedback]")
                # Automatically request feedback from the LLM
                self.on_user_speech("Please give me feedback on my overall performance.")
                break
            await asyncio.sleep(1.0)



    def run_coroutine(self, coro):
        """Utility to safely run a coroutine in the background thread loop."""
        if self.loop and self.loop.is_running():
            return asyncio.run_coroutine_threadsafe(coro, self.loop)
        logger.warning("run_coroutine: event loop not running, discarding coroutine %s", coro.__qualname__)
        return None

    # --- Actions called from UI ---
    def select_session(self, session_id: str):
        self.current_session_id = session_id
        self.run_coroutine(self._load_session_history(session_id))

    async def _load_session_history(self, session_id: str):
        history = await self.db.get_session_history(session_id)
        self.ui_update("load_history", history)

    def create_new_session(self, title: str):
        self.run_coroutine(self._create_new_session(title))

    async def _create_new_session(self, title: str):
        session_id = await self.db.create_session(title)
        self.current_session_id = session_id
        self.interview_active = False
        self.documents_loaded = False
        self.document_context = ""
        # Refresh sidebar
        sessions = await self.db.get_last_three_sessions()
        self.ui_update("sessions_refresh", sessions)
        self.ui_update("load_history", [])

    def trigger_interrupt(self):
        """Mutes TTS output immediately and resets state to listening."""
        logger.info("Interrupt event triggered.")
        self.tts.stop()
        if self.stream_task:
            self.stream_task.cancel()
        self.set_app_state("LISTENING")
        self.ui_update("add_system_message", "[Audio Interrupted]")

    def handle_text_submit(self, text: str):
        """Allows user to type text instead of speaking."""
        if text.strip():
            self.on_user_speech(text)

    def set_document_context(self, text: str):
        """Loads uploaded document, chunks it, embeds via Ollama, stores in ChromaDB."""
        self.run_coroutine(self._process_document(text))

    async def _process_document(self, text: str):
        try:
            if not self.current_session_id:
                self.current_session_id = await self.db.create_session("Interview Prep")
                sessions = await self.db.get_last_three_sessions()
                self.ui_update("sessions_refresh", sessions)

            chunks = await self.embedder.add_document(self.current_session_id, text)
            self.documents_loaded = True
            self.document_context = text
            self.set_app_state("DOCUMENTS_READY")
            self.ui_update("documents_loaded", True)
            self.ui_update("add_system_message",
                f"[Document: {chunks} chunks stored — starting research]")
            logger.info("Document embedded (%d chunks) for session %s.", chunks, self.current_session_id[:8])

            # Auto-trigger research pipeline
            self.run_coroutine(self._run_research_pipeline(text))
        except Exception as e:
            logger.error("Document processing failed: %s", e, exc_info=True)
            self.ui_update("add_system_message", f"[Error processing document: {e}]")

    async def _run_research_pipeline(self, doc_text: str):
        """Run the multi-agent research pipeline (resume analysis + company/repo research)."""
        try:
            self.set_app_state("RESEARCHING")
            self.ui_update("add_system_message", "[Researching resume, company, and GitHub links...]")

            def progress_callback(phase: str):
                logger.info("Research pipeline phase: %s", phase)

            self.research_briefing = ""
            result = await run_research_pipeline(
                resume_text=doc_text,
                job_description_text=doc_text,
                progress_callback=progress_callback,
            )

            if result.briefing:
                self.research_briefing = result.briefing.raw_findings
                briefing_text = self._format_briefing_for_chat(result.briefing)
                self.ui_update("add_system_message", briefing_text)
                self.ui_update("research_complete", True)
                logger.info("Research pipeline complete — briefing stored.")
            else:
                self.ui_update("add_system_message", "[Research complete — no significant findings]")
                self.ui_update("research_complete", True)

            # Ensure UI knows docs are ready even after research
            if not self.documents_loaded:
                self.documents_loaded = True
                self.ui_update("documents_loaded", True)
            self.set_app_state("DOCUMENTS_READY")
        except Exception as e:
            logger.error("Research pipeline failed: %s", e, exc_info=True)
            self.ui_update("add_system_message", f"[Research error: {e}]")
            self.set_app_state("DOCUMENTS_READY")

    def re_run_research(self):
        """Called from UI when user clicks research button."""
        if self.document_context:
            self.run_coroutine(self._run_research_pipeline(self.document_context))

    @staticmethod
    def _format_briefing_for_chat(briefing) -> str:
        lines = ["[Interview Briefing — Multi-Agent Research Complete]"]
        if briefing.candidate_profile:
            lines.append(f"Profile: {briefing.candidate_profile}")
        if briefing.key_skills:
            lines.append(f"Key Skills: {', '.join(briefing.key_skills[:8])}")
        if briefing.gaps_to_probe:
            lines.append(f"Gaps to Probe: {', '.join(briefing.gaps_to_probe[:5])}")
        if briefing.recommended_focus_areas:
            lines.append(f"Focus Areas: {', '.join(briefing.recommended_focus_areas[:5])}")
        if briefing.interview_questions_suggestions:
            lines.append("Suggested Questions:")
            for q in briefing.interview_questions_suggestions[:3]:
                lines.append(f"  • {q}")
        return "\n".join(lines)

    # --- Event handling ---
    def on_user_speech(self, text: str):
        """Called when STT has transcribed speech or text submitted."""
        if self.state in ("THINKING", "SPEAKING"):
            # If system is working, an interruption was already or needs to be handled
            self.tts.stop()
            if self.stream_task:
                self.stream_task.cancel()

        self.set_app_state("THINKING")
        self.ui_update("add_message", {"role": "user", "content": text})
        
        # Save user message & run LLM streaming
        self.run_coroutine(self._process_llm_pipeline(text))

    async def _process_llm_pipeline(self, user_text: str):
        try:
            # Ensure session exists
            if not self.current_session_id:
                self.current_session_id = await self.db.create_session("New Session")
                sessions = await self.db.get_last_three_sessions()
                self.ui_update("sessions_refresh", sessions)

            # Save user message to SQLite
            await self.db.save_message(self.current_session_id, "user", user_text)

            # Plays 300ms "filler" breath/thinking sound in a background thread to prevent block
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(None, self.filler.play)

            # Detect if the user is asking for feedback
            feedback_keywords = ["feedback", "how did i do", "how was i",
                                "performance", "evaluate", "assess", "rate me"]
            is_feedback_request = any(kw in user_text.lower() for kw in feedback_keywords)

            # When feedback is requested during an interview, send the full conversation history
            if is_feedback_request and self.interview_active:
                self.interview_active = False
                self.stt.pause()
                history = await self.db.get_session_history(self.current_session_id)
                self.set_app_state("FEEDBACK")
                self.ui_update("add_system_message", "[Generating feedback...]")
            else:
                history = await self.db.get_context_window(self.current_session_id, exchange_count=3)

            # Query ChromaDB for relevant document chunks (RAG)
            if self.documents_loaded and (self.interview_active or is_feedback_request):
                try:
                    query_text = "Comprehensive context for performance evaluation" if is_feedback_request else user_text
                    chunks = await self.embedder.query(self.current_session_id, query_text)
                    if chunks:
                        self.document_context = "\n\n".join(chunks)
                    logger.debug("RAG: %d chunks retrieved for query.", len(chunks) if chunks else 0)
                except Exception as e:
                    logger.warning("RAG query failed: %s", e)

            # Start streaming response
            self.stream_task = asyncio.create_task(self._stream_llm_response(history))
        except Exception as e:
            logger.error("LLM pipeline failed: %s", e, exc_info=True)
            self.ui_update("add_system_message", f"[Error: {e}]")
            self.set_app_state("LISTENING")

    async def _stream_llm_response(self, history):
        full_response = []
        sentence_buffer = ""
        
        # Update UI to signal start of assistant response
        self.ui_update("add_message_stream_start", None)

        try:
            async for chunk in self.brain.stream_response(history, self.document_context):
                full_response.append(chunk)
                sentence_buffer += chunk

                # Stream character updates to the chat window immediately
                self.ui_update("add_message_stream_chunk", chunk)

                # --- Smart sentence flushing ---
                # Split on: sentence-ending punctuation OR newline OR after ~12 words
                # This ensures TTS fires even when the LLM omits punctuation (e.g. gemma3:1b).
                flushed = False

                # 1. Split on hard sentence boundaries (.  !  ?  \n)
                parts = re.split(r'(?<=[.!?\n])\s*', sentence_buffer)
                if len(parts) > 1:
                    for part in parts[:-1]:
                        part = part.strip()
                        if part:
                            self.set_app_state("SPEAKING")
                            await self.tts.speak(part)
                    sentence_buffer = parts[-1]
                    flushed = True

                # 2. Flush on word-count threshold (catches models that skip punctuation)
                if not flushed and len(sentence_buffer.split()) >= 12:
                    sentence = sentence_buffer.strip()
                    if sentence:
                        self.set_app_state("SPEAKING")
                        await self.tts.speak(sentence)
                    sentence_buffer = ""

            # Speak any remaining text after streaming ends
            remaining = sentence_buffer.strip()
            if remaining:
                self.set_app_state("SPEAKING")
                await self.tts.speak(remaining)

            # Save assistant message to SQLite database
            final_assistant_text = "".join(full_response)
            await self.db.save_message(self.current_session_id, "assistant", final_assistant_text)
            
        except asyncio.CancelledError:
            logger.info("LLM streaming task cancelled.")
        finally:
            self.set_app_state("LISTENING")

    def shutdown(self):
        """Cleanup all engine and database resources."""
        self.interview_active = False
        self.stt.pause()
        self.tts.close()
        self.stt.stop()
        self.filler.close()
        if self.loop:
            self.loop.call_soon_threadsafe(self.loop.stop)
