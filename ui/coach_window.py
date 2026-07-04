import asyncio
import threading
import customtkinter as ctk

from core.session_state import SessionState


class CoachWindow(ctk.CTkToplevel):
    def __init__(self, parent, orchestrator, session_state: SessionState):
        super().__init__(parent)
        self.title("Coaching Assistant")
        self.geometry("700x500")
        self.minsize(500, 400)

        self.orchestrator = orchestrator
        self.session_state = session_state
        self._build_ui()
        self._update_context_label()
        self.focus()

    def _build_ui(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # Chat area
        self.chat = ctk.CTkScrollableFrame(self)
        self.chat.grid(row=0, column=0, sticky="nsew", padx=12, pady=(12, 4))

        # Input
        inp = ctk.CTkFrame(self, fg_color="transparent")
        inp.grid(row=1, column=0, sticky="ew", padx=12, pady=(4, 12))
        inp.grid_columnconfigure(0, weight=1)

        self.entry = ctk.CTkEntry(inp, placeholder_text="Ask a question about interview prep...")
        self.entry.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.entry.bind("<Return>", lambda e: self._on_ask())

        self.ask_btn = ctk.CTkButton(inp, text="Ask", width=70, height=30,
                                     command=self._on_ask)
        self.ask_btn.grid(row=0, column=1, padx=(0, 4))

        self.refresh_btn = ctk.CTkButton(
            inp, text="Refresh", width=60, height=30,
            fg_color="#374151", hover_color="#4B5563",
            command=self._on_refresh,
        )
        self.refresh_btn.grid(row=0, column=2)

        # Context indicator
        self.context_label = ctk.CTkLabel(
            self, text="",
            font=ctk.CTkFont(size=10, slant="italic"),
            text_color="#6B7280",
            anchor="w",
        )
        self.context_label.grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 6))

        self._add_bot_msg("Hello! I'm your coaching assistant. Ask me anything about interview preparation, and I'll use your resume and session history to provide personalized advice.")

    def _update_context_label(self):
        parts = []
        if self.session_state.merged_doc_text:
            parts.append("Resume ✓")
        else:
            parts.append("Resume ✗")
        n = len(self.session_state.selected_session_ids)
        if n:
            parts.append(f"Sessions: {n}")
        self.context_label.configure(text="  |  ".join(parts) if parts else "")

    def _on_refresh(self):
        self._update_context_label()
        if self.session_state.selected_session_ids:
            self._add_bot_msg("Refreshing session summaries...")
            self.refresh_btn.configure(state="disabled")
            threading.Thread(target=self._refresh_summaries, daemon=True).start()

    def _refresh_summaries(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            summaries = loop.run_until_complete(
                self.session_state.summarize_sessions(self.session_state.selected_session_ids)
            )
            if summaries:
                self.after(0, lambda: self._update_last_msg(
                    f"Session summaries refreshed:\n{summaries}"
                ))
            else:
                self.after(0, lambda: self._update_last_msg(
                    "No session data available yet."
                ))
        except Exception as e:
            self.after(0, lambda: self._update_last_msg(f"[Refresh error: {e}]"))
        finally:
            loop.close()
            self.after(0, lambda: self.refresh_btn.configure(state="normal"))

    def _on_ask(self):
        question = self.entry.get().strip()
        if not question:
            return
        self.entry.delete(0, "end")
        self._add_user_msg(question)
        self.ask_btn.configure(state="disabled", text="Thinking...")
        self._add_bot_msg("...")

        threading.Thread(target=self._query_llm, args=(question,), daemon=True).start()

    def _query_llm(self, question: str):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            context_parts = []
            if self.session_state.merged_doc_text:
                context_parts.append(f"Resume/JD Context:\n{self.session_state.merged_doc_text[:1500]}")
            if self.session_state.research_briefing:
                context_parts.append(f"Research Briefing:\n{self.session_state.research_briefing}")
            has_sessions = False
            if self.session_state.selected_session_ids:
                summaries = loop.run_until_complete(
                    self.session_state.summarize_sessions(self.session_state.selected_session_ids)
                )
                if summaries:
                    context_parts.append(f"Previous Session Summaries:\n{summaries}")
                    has_sessions = True

            context = "\n\n".join(context_parts)

            if has_sessions:
                session_note = (
                    "The user has selected specific interview session(s). "
                    "Reference specific moments, answers, or feedback from those sessions "
                    "in your response to provide personalized coaching."
                )
            else:
                session_note = (
                    "No interview session history is available. "
                    "Provide general coaching advice based on the resume and job description."
                )

            prompt = (
                "You are an expert interview coaching assistant. Answer the user's question "
                "based on the provided context (resume, job description, session history).\n"
                "Be specific, actionable, and encouraging.\n\n"
                f"{session_note}\n\n"
                f"Context:\n{context}\n\n"
                f"User Question: {question}"
            )

            from core.brain import Brain
            brain = Brain()
            answer = loop.run_until_complete(
                brain.direct_query(prompt, max_tokens=800, temperature=0.4)
            )
            self.after(0, lambda: self._update_last_msg(answer))
        except Exception as e:
            self.after(0, lambda: self._update_last_msg(f"[Error: {e}]"))
        finally:
            loop.close()
            self.after(0, lambda: self.ask_btn.configure(state="normal", text="Ask"))

    def _add_user_msg(self, text: str):
        frame = ctk.CTkFrame(self.chat, fg_color="transparent")
        frame.pack(fill="x", padx=4, pady=3, anchor="e")
        lbl = ctk.CTkLabel(frame, text=text,
                           fg_color="#1F2937", text_color="#E5E7EB",
                           font=ctk.CTkFont(size=11),
                           justify="left", anchor="w",
                           corner_radius=8, padx=10, pady=6,
                           wraplength=450)
        lbl.pack(side="right", padx=4)
        self.chat._parent_canvas.yview_moveto(1.0)

    def _add_bot_msg(self, text: str):
        self._bot_label = ctk.CTkLabel(
            self.chat, text=text,
            fg_color="#111827", text_color="#E5E7EB",
            font=ctk.CTkFont(size=11),
            justify="left", anchor="w",
            corner_radius=8, padx=10, pady=6,
            wraplength=450
        )
        self._bot_label.pack(fill="x", padx=4, pady=3, anchor="w")
        self.chat._parent_canvas.yview_moveto(1.0)

    def _update_last_msg(self, text: str):
        if hasattr(self, '_bot_label') and self._bot_label.winfo_exists():
            self._bot_label.configure(text=text)
            self.chat._parent_canvas.yview_moveto(1.0)
