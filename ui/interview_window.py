import queue as q_module
import tkinter as tk
import customtkinter as ctk

from core.session_state import SessionState


class InterviewWindow(ctk.CTkToplevel):
    def __init__(self, parent, orchestrator, session_state: SessionState):
        super().__init__(parent)
        self.title("Interview Coach")
        self.geometry("760x520")
        self.minsize(640, 420)

        self.orchestrator = orchestrator
        self.session_state = session_state
        self.update_queue: q_module.Queue = q_module.Queue()

        self.current_stream_bubble = None
        self.current_stream_text = ""
        self.stream_bubble_frame = None

        self._build_ui()

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(50, self._process_queue)
        self._add_system_msg("Upload a resume in the Dashboard sidebar, then click Start Interview.")
        self.focus()

    def handle_event(self, event_type: str, data):
        self.update_queue.put((event_type, data))

    def _build_ui(self):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # ── Sidebar ─────────────────────────────────────────────────
        side = ctk.CTkFrame(self, width=170, corner_radius=0)
        side.grid(row=0, column=0, sticky="nsew")
        side.grid_rowconfigure(6, weight=1)

        ctk.CTkLabel(side, text="INTERVIEW",
                     font=ctk.CTkFont(size=14, weight="bold")
                     ).grid(row=0, column=0, padx=14, pady=(14, 4))

        self.start_btn = ctk.CTkButton(
            side, text="Start Interview", height=30,
            fg_color="#059669", hover_color="#047857",
            command=self._on_start, state="disabled"
        )
        self.start_btn.grid(row=1, column=0, padx=14, pady=(0, 4), sticky="ew")

        self.stop_session_btn = ctk.CTkButton(
            side, text="Stop Session", height=28,
            fg_color="#DC2626", hover_color="#B91C1C",
            command=self._on_stop_session, state="disabled"
        )
        self.stop_session_btn.grid(row=2, column=0, padx=14, pady=(0, 6), sticky="ew")

        self.research_btn = ctk.CTkButton(
            side, text="Research & Analyze", height=28,
            fg_color="#6366F1", hover_color="#4F46E5",
            command=self._on_research, state="disabled"
        )
        self.research_btn.grid(row=3, column=0, padx=14, pady=(0, 6), sticky="ew")

        self.upload_btn = ctk.CTkButton(
            side, text="Upload Doc", height=28,
            fg_color="#2b2b2b", hover_color="#3b3b3b",
            command=self._on_upload
        )
        self.upload_btn.grid(row=4, column=0, padx=14, pady=(0, 6), sticky="ew")

        # Status bar at bottom of sidebar
        self.status_bar = ctk.CTkLabel(
            side, text="Ready",
            font=ctk.CTkFont(size=10),
            fg_color="#1E1E24", corner_radius=6,
            anchor="w", padx=8, pady=4
        )
        self.status_bar.grid(row=7, column=0, padx=10, pady=10, sticky="sew")

        # ── Main area ──────────────────────────────────────────────
        main = ctk.CTkFrame(self, fg_color="transparent")
        main.grid(row=0, column=1, sticky="nsew", padx=8, pady=8)
        main.grid_rowconfigure(1, weight=1)
        main.grid_columnconfigure(0, weight=1)

        # Top bar
        top = ctk.CTkFrame(main, height=32, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 6))

        self.session_title = ctk.CTkLabel(
            top, text="Session: Default",
            font=ctk.CTkFont(size=12, weight="bold")
        )
        self.session_title.pack(side="left")

        self.timer_label = ctk.CTkLabel(
            top, text="",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#22C55E"
        )
        self.timer_label.pack(side="left", padx=8)

        self.state_indicator = ctk.CTkLabel(
            top, text="IDLE",
            font=ctk.CTkFont(size=10, weight="bold"),
            fg_color="#3A3A3A", corner_radius=4, padx=6, pady=1
        )
        self.state_indicator.pack(side="right")

        self.voice_instruction = ctk.CTkLabel(
            top, text="Upload a document to begin",
            font=ctk.CTkFont(size=11), text_color="#9CA3AF"
        )
        self.voice_instruction.pack(side="left", padx=12)

        # Chat area
        self.chat_container = ctk.CTkScrollableFrame(main)
        self.chat_container.grid(row=1, column=0, sticky="nsew")

        # Input row
        inp = ctk.CTkFrame(main, fg_color="transparent")
        inp.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        inp.grid_columnconfigure(0, weight=1)

        self.text_entry = ctk.CTkEntry(inp, placeholder_text="Type a message...")
        self.text_entry.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.text_entry.bind("<Return>", lambda e: self._on_send())

        self.send_btn = ctk.CTkButton(inp, text="Send", width=60, height=30,
                                      command=self._on_send)
        self.send_btn.grid(row=0, column=1, padx=(0, 6))

        self.stop_btn = ctk.CTkButton(inp, text="Stop", width=60, height=30,
                                      fg_color="#D90429", hover_color="#EF233C",
                                      command=self._on_interrupt)
        self.stop_btn.grid(row=0, column=2)

    # ── Actions ────────────────────────────────────────────────────

    def _on_send(self):
        text = self.text_entry.get().strip()
        if text:
            self.orchestrator.handle_text_submit(text)
            self.text_entry.delete(0, tk.END)

    def _on_interrupt(self):
        self.orchestrator.trigger_interrupt()

    def _on_start(self):
        self.orchestrator.start_interview()
        self.start_btn.configure(state="disabled", text="▶ Started")
        self.stop_session_btn.configure(state="normal")

    def _on_stop_session(self):
        self.orchestrator.stop_interview()

    def _on_research(self):
        self.orchestrator.re_run_research()

    def _on_upload(self):
        from tkinter import filedialog
        import os
        path = filedialog.askopenfilename(filetypes=[("Documents", "*.pdf *.txt *.docx"), ("All Files", "*.*")])
        if path:
            text = self._extract_text(path)
            if text:
                self.orchestrator.set_document_context(text)

    def _extract_text(self, path: str) -> str:
        ext = os.path.splitext(path)[1].lower()
        try:
            if ext == ".txt":
                with open(path, "r", encoding="utf-8", errors="ignore") as f:
                    return f.read()
            elif ext == ".pdf":
                import fitz
                return "".join(page.get_text() for page in fitz.open(path))
            elif ext == ".docx":
                import docx
                return "\n".join(p.text for p in docx.Document(path).paragraphs)
        except Exception as e:
            self._add_system_msg(f"Failed to parse document: {e}")
        return ""

    # ── Queue processing ───────────────────────────────────────────

    def _process_queue(self):
        while not self.update_queue.empty():
            try:
                event_type, data = self.update_queue.get_nowait()
                self._handle_event(event_type, data)
            except q_module.Empty:
                break
        if self.winfo_exists():
            self.after(50, self._process_queue)

    def _handle_event(self, event_type: str, data):
        if event_type == "status":
            parts = []
            icons = {"cloud": "🧠", "stt": "🎤", "tts": "🔊", "embed": "📄"}
            for k in ("cloud", "stt", "tts", "embed"):
                v = data.get(k, "")
                parts.append(f"{icons.get(k, '')}{v}")
            self.status_bar.configure(text=" | ".join(parts))

        elif event_type == "state_change":
            colors = {
                "IDLE": "#3A3A3A", "DOCUMENTS_READY": "#F59E0B",
                "RESEARCHING": "#6366F1", "INTERVIEW_ACTIVE": "#22C55E",
                "LISTENING": "#22C55E", "RECORDING": "#EF233C",
                "THINKING": "#EAB308", "SPEAKING": "#3B82F6",
                "FEEDBACK": "#8B5CF6",
            }
            self.state_indicator.configure(text=data, fg_color=colors.get(data, "#3A3A3A"))

            banners = {
                "IDLE": ("Upload a document to begin", "#9CA3AF"),
                "DOCUMENTS_READY": ("Ready — click Start", "#F59E0B"),
                "RESEARCHING": ("Researching...", "#6366F1"),
                "INTERVIEW_ACTIVE": ("First question...", "#22C55E"),
                "LISTENING": ("Mic on — speak now", "#22C55E"),
                "RECORDING": ("Listening...", "#EF233C"),
                "THINKING": ("Thinking...", "#EAB308"),
                "SPEAKING": ("Speaking — say to stop", "#3B82F6"),
                "FEEDBACK": ("Generating feedback...", "#8B5CF6"),
            }
            text, color = banners.get(data, ("Mic active", "#22C55E"))
            self.voice_instruction.configure(text=text, text_color=color)

        elif event_type == "add_message":
            self._add_chat_bubble(data["role"], data["content"])

        elif event_type == "add_system_message":
            self._add_system_msg(data)

        elif event_type in ("documents_loaded", "research_complete"):
            self.start_btn.configure(state="normal")
            self.research_btn.configure(state="normal")

        elif event_type == "interview_start":
            total = data.get("total_seconds", 1800)
            self.timer_label.configure(text=f"⏱ {total // 60}:00")

        elif event_type == "timer_tick":
            rem = data
            self.timer_label.configure(text=f"⏱ {rem // 60:02d}:{rem % 60:02d}")
            if rem <= 120:
                self.timer_label.configure(text_color="#EF4444")
            elif rem <= 300:
                self.timer_label.configure(text_color="#F59E0B")

        elif event_type == "timer_expired":
            self.timer_label.configure(text="⏱ 00:00", text_color="#EF4444")
            self.start_btn.configure(state="disabled", text="▶ Time's Up")
            self.stop_session_btn.configure(state="disabled")

        elif event_type == "stop_interview":
            self.timer_label.configure(text="")
            self.start_btn.configure(state="normal", text="Start Interview")
            self.stop_session_btn.configure(state="disabled")

        elif event_type == "add_message_stream_start":
            self.current_stream_text = ""
            self.stream_bubble_frame = ctk.CTkFrame(self.chat_container, fg_color="transparent")
            self.stream_bubble_frame.pack(fill="x", padx=4, pady=3, anchor="w")
            self.current_stream_bubble = ctk.CTkLabel(
                self.stream_bubble_frame, text="Coach:\n",
                fg_color="#111827", text_color="#E5E7EB",
                font=ctk.CTkFont(size=11),
                justify="left", anchor="w",
                corner_radius=8, padx=10, pady=6, wraplength=400,
            )
            self.current_stream_bubble.pack(side="left", padx=6)

        elif event_type == "add_message_stream_chunk":
            if self.current_stream_bubble:
                self.current_stream_text += data
                self.current_stream_bubble.configure(text=f"Coach:\n{self.current_stream_text}")
                self.chat_container._parent_canvas.yview_moveto(1.0)

        elif event_type == "load_history":
            for w in self.chat_container.winfo_children():
                w.destroy()
            for item in data:
                self._add_chat_bubble(item["role"], item["content"])
            self.timer_label.configure(text="")
            self.start_btn.configure(state="disabled", text="▶ Start Interview")

    # ── Chat rendering ─────────────────────────────────────────────

    def _add_chat_bubble(self, role: str, content: str):
        frame = ctk.CTkFrame(self.chat_container, fg_color="transparent")
        frame.pack(fill="x", padx=4, pady=3, anchor="w")
        is_user = role == "user"
        bg = "#1F2937" if is_user else "#111827"
        label = f"You:\n{content}" if is_user else f"Coach:\n{content}"
        bubble = ctk.CTkLabel(frame, text=label,
                              fg_color=bg, text_color="#E5E7EB",
                              font=ctk.CTkFont(size=11),
                              justify="left", anchor="w",
                              corner_radius=8, padx=10, pady=6, wraplength=400)
        bubble.pack(side="right" if is_user else "left", padx=6)
        self.chat_container._parent_canvas.yview_moveto(1.0)

    def _add_system_msg(self, text: str):
        lbl = ctk.CTkLabel(self.chat_container, text=text,
                           text_color="#6B7280",
                           font=ctk.CTkFont(size=9, slant="italic"))
        lbl.pack(fill="x", pady=1)

    def _on_close(self):
        self.orchestrator.stt.pause()
        self.destroy()
