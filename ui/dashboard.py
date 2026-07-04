import os
import queue
import subprocess
import sys
import tkinter as tk
from tkinter import filedialog
from typing import Optional
import customtkinter as ctk

from core.orchestrator import Orchestrator
from core.session_state import SessionState
from ui.interview_window import InterviewWindow
from ui.analysis_window import AnalysisWindow
from ui.coach_window import CoachWindow
from ui.job_search_window import JobSearchWindow

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

FEATURE_COLORS = {
    "interview": "#059669",
    "analysis": "#6366F1",
    "coach": "#D97706",
    "jobs": "#0284C7",
}

FEATURE_ICONS = {
    "interview": "🎤",
    "analysis": "📄",
    "coach": "💬",
    "jobs": "🔍",
}


class DashboardApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("AI Interview Coach - Dashboard")
        self.geometry("960x640")
        self.minsize(800, 500)

        self.update_queue: queue.Queue = queue.Queue()
        self.session_state = SessionState()
        self.orchestrator = Orchestrator(self.queue_ui_update)
        self.orchestrator.start()

        self.interview_window: Optional[InterviewWindow] = None
        self.session_checkboxes: list[tuple[str, ctk.CTkCheckBox]] = []
        self._docs_loaded = False
        self._research_done = False

        self._build_ui()
        self.after(50, self._process_queue)
        self.orchestrator.create_new_session("Default Session")
        self.protocol("WM_DELETE_WINDOW", self._on_closing)

    def queue_ui_update(self, event_type: str, data):
        self.update_queue.put((event_type, data))

    def _build_ui(self):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # ── Sidebar ─────────────────────────────────────────────────
        side = ctk.CTkFrame(self, width=220, corner_radius=0)
        side.grid(row=0, column=0, sticky="nsew")
        side.grid_rowconfigure(4, weight=1)

        ctk.CTkLabel(side, text="DASHBOARD",
                     font=ctk.CTkFont(size=16, weight="bold")
                     ).grid(row=0, column=0, padx=14, pady=(14, 8))

        # Upload buttons
        self.upload_resume_btn = ctk.CTkButton(
            side, text="Upload Resume", height=28,
            command=self._on_upload_resume,
        )
        self.upload_resume_btn.grid(row=1, column=0, padx=14, pady=(0, 4), sticky="ew")

        self.upload_jd_btn = ctk.CTkButton(
            side, text="Upload Job Description", height=28,
            command=self._on_upload_jd,
        )
        self.upload_jd_btn.grid(row=2, column=0, padx=14, pady=(0, 8), sticky="ew")

        # Session list
        ctk.CTkLabel(side, text="Sessions",
                     font=ctk.CTkFont(size=11, weight="bold")
                     ).grid(row=3, column=0, padx=14, pady=(0, 4), sticky="w")

        self.sessions_frame = ctk.CTkScrollableFrame(side, height=200)
        self.sessions_frame.grid(row=4, column=0, padx=8, pady=(0, 8), sticky="nsew")

        # Status bar
        self.status_bar = ctk.CTkLabel(
            side, text="Starting...",
            font=ctk.CTkFont(size=10),
            fg_color="#1E1E24", corner_radius=6,
            anchor="w",
        )
        self.status_bar.grid(row=5, column=0, padx=10, pady=(0, 10), sticky="sew")

        # Action row
        action_frame = ctk.CTkFrame(side, fg_color="transparent")
        action_frame.grid(row=6, column=0, padx=10, pady=(0, 10), sticky="ew")
        action_frame.grid_columnconfigure(0, weight=1)
        action_frame.grid_columnconfigure(1, weight=1)

        self.new_session_btn = ctk.CTkButton(
            action_frame, text="+ Session", height=26,
            command=self._on_new_session,
        )
        self.new_session_btn.grid(row=0, column=0, padx=(0, 3), sticky="ew")

        self.admin_btn = ctk.CTkButton(
            action_frame, text="Admin", height=26,
            fg_color="#6B7280", hover_color="#4B5563",
            command=self._open_admin_panel,
        )
        self.admin_btn.grid(row=0, column=1, padx=(3, 0), sticky="ew")

        # ── Main area ───────────────────────────────────────────────
        main = ctk.CTkFrame(self, fg_color="transparent")
        main.grid(row=0, column=1, sticky="nsew", padx=16, pady=16)
        main.grid_columnconfigure((0, 1), weight=1)
        main.grid_rowconfigure((0, 1), weight=1)

        # Feature cards
        self._create_card(main, "Interview Coach", FEATURE_ICONS["interview"],
                          "Voice-based mock interview with AI coach", "interview", 0, 0)
        self._create_card(main, "Resume Analysis", FEATURE_ICONS["analysis"],
                          "Analyze resume vs JD, get recommendations", "analysis", 0, 1)
        self._create_card(main, "Coaching Assistant", FEATURE_ICONS["coach"],
                          "Ask questions about interview prep", "coach", 1, 0)
        self._create_card(main, "Job Search", FEATURE_ICONS["jobs"],
                          "Find matching job postings online", "jobs", 1, 1)

    def _create_card(self, parent, title, icon, desc, feature, row, col):
        color = FEATURE_COLORS.get(feature, "#3A3A3A")
        card = ctk.CTkFrame(parent, corner_radius=12, border_width=1, border_color="#2D2D2D")
        card.grid(row=row, column=col, padx=8, pady=8, sticky="nsew")
        card.grid_columnconfigure(0, weight=1)
        card.grid_rowconfigure(1, weight=1)

        header = ctk.CTkLabel(card, text=f"{icon}  {title}",
                              font=ctk.CTkFont(size=18, weight="bold"),
                              anchor="w")
        header.grid(row=0, column=0, sticky="w", padx=16, pady=(16, 4))

        desc_lbl = ctk.CTkLabel(card, text=desc,
                                font=ctk.CTkFont(size=11),
                                text_color="#9CA3AF", anchor="w")
        desc_lbl.grid(row=1, column=0, sticky="nw", padx=16, pady=(0, 8))

        open_btn = ctk.CTkButton(card, text="Open", height=32,
                                 fg_color=color, hover_color=self._darken(color),
                                 command=lambda f=feature: self._open_feature(f))
        open_btn.grid(row=2, column=0, padx=16, pady=(4, 16), sticky="ew")

        # Hover effect
        card.bind("<Enter>", lambda e, c=card: c.configure(border_color=color))
        card.bind("<Leave>", lambda e, c=card: c.configure(border_color="#2D2D2D"))

    @staticmethod
    def _darken(hex_color: str) -> str:
        try:
            h = hex_color.lstrip("#")
            r, g, b = int(h[:2], 16), int(h[2:4], 16), int(h[4:], 16)
            f = 0.8
            return f"#{int(r*f):02x}{int(g*f):02x}{int(b*f):02x}"
        except Exception:
            return "#333333"

    # ── Feature Launchers ──────────────────────────────────────────

    def _open_feature(self, feature: str):
        if feature == "interview":
            self._open_interview()
        elif feature == "analysis":
            self._open_analysis()
        elif feature == "coach":
            self._open_coach()
        elif feature == "jobs":
            self._open_jobs()

    def _open_interview(self):
        if self.interview_window and self.interview_window.winfo_exists():
            self.interview_window.lift()
            return
        self.interview_window = InterviewWindow(self, self.orchestrator, self.session_state)
        self.interview_window.protocol("WM_DELETE_WINDOW", self._on_interview_close)
        # Forward stored document/research state to the new window
        if self._docs_loaded:
            self.interview_window.handle_event("documents_loaded", True)
        if self._research_done:
            self.interview_window.handle_event("research_complete", True)
        self.interview_window.focus()

    def _on_interview_close(self):
        if self.interview_window:
            self.interview_window.destroy()
            self.interview_window = None

    def _open_analysis(self):
        AnalysisWindow(self, self.orchestrator, self.session_state)

    def _open_coach(self):
        CoachWindow(self, self.orchestrator, self.session_state)

    def _open_jobs(self):
        JobSearchWindow(self, self.orchestrator, self.session_state)

    def _open_admin_panel(self):
        admin_path = os.path.join(os.path.dirname(__file__), "..", "admin", "admin_panel.py")
        subprocess.Popen([sys.executable, os.path.abspath(admin_path)], cwd=os.getcwd())

    # ── Upload handlers ────────────────────────────────────────────

    def _on_upload_resume(self):
        path = filedialog.askopenfilename(filetypes=[("Documents", "*.pdf *.txt *.docx"), ("All Files", "*.*")])
        if path:
            text = self._extract_text(path)
            if text:
                self.session_state.resume_text = text
                self.session_state.merged_doc_text = (
                    f"Resume:\n{text}\n\nJob Description:\n{self.session_state.job_description_text}"
                    if self.session_state.job_description_text else text
                )
                self._process_document(text, "Resume uploaded")
                self.upload_resume_btn.configure(text=f"Resume: {os.path.basename(path)[:20]}")

    def _on_upload_jd(self):
        path = filedialog.askopenfilename(filetypes=[("Documents", "*.pdf *.txt *.docx"), ("All Files", "*.*")])
        if path:
            text = self._extract_text(path)
            if text:
                self.session_state.job_description_text = text
                self.session_state.merged_doc_text = (
                    f"Resume:\n{self.session_state.resume_text}\n\nJob Description:\n{text}"
                    if self.session_state.resume_text else text
                )
                self._process_document(text, "Job description uploaded")
                self.upload_jd_btn.configure(text=f"JD: {os.path.basename(path)[:20]}")

    def _process_document(self, text: str, label: str):
        self.orchestrator.set_document_context(text)
        self.update_queue.put(("add_system_message", f"[{label}]"))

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
            self.update_queue.put(("add_system_message", f"[Parse error: {e}]"))
        return ""

    # ── Session management ─────────────────────────────────────────

    def _on_new_session(self):
        dialog = ctk.CTkInputDialog(text="Enter Session Topic:", title="New Session")
        title = dialog.get_input()
        if title:
            self.orchestrator.create_new_session(title)

    def _on_session_select(self, session_id: str, var: tk.BooleanVar):
        if var.get():
            if session_id not in self.session_state.selected_session_ids:
                self.session_state.selected_session_ids.append(session_id)
        else:
            if session_id in self.session_state.selected_session_ids:
                self.session_state.selected_session_ids.remove(session_id)

    def _refresh_sessions(self, sessions: list[dict]):
        for cb_frame, _ in self.session_checkboxes:
            cb_frame.destroy()
        self.session_checkboxes.clear()

        for s in sessions:
            sid = s["session_id"]
            title = s.get("title", "Session")[:28]
            var = tk.BooleanVar(value=sid in self.session_state.selected_session_ids)
            frame = ctk.CTkFrame(self.sessions_frame, fg_color="transparent")
            frame.pack(fill="x", pady=2)
            cb = ctk.CTkCheckBox(frame, text=title, variable=var,
                                  command=lambda s_id=sid, v=var: self._on_session_select(s_id, v),
                                  font=ctk.CTkFont(size=10))
            cb.pack(side="left", fill="x", expand=True)
            self.session_checkboxes.append((frame, var))

    # ── Queue processing ───────────────────────────────────────────

    def _process_queue(self):
        while not self.update_queue.empty():
            try:
                event_type, data = self.update_queue.get_nowait()

                if event_type == "status":
                    parts = []
                    for k in ("cloud", "stt", "tts", "embed"):
                        v = data.get(k, "")
                        icons = {"cloud": "🧠", "stt": "🎤", "tts": "🔊", "embed": "📄"}
                        parts.append(f"{icons.get(k, '')}{v}")
                    self.status_bar.configure(text=" | ".join(parts))

                elif event_type in ("state_change", "add_message", "add_message_stream_start",
                                    "add_message_stream_chunk", "timer_tick", "timer_expired",
                                    "interview_start", "add_system_message"):
                    if self.interview_window and self.interview_window.winfo_exists():
                        self.interview_window.handle_event(event_type, data)

                elif event_type == "documents_loaded":
                    self._docs_loaded = True
                    if self.interview_window and self.interview_window.winfo_exists():
                        self.interview_window.handle_event(event_type, data)

                elif event_type == "research_complete":
                    self._research_done = True
                    if self.interview_window and self.interview_window.winfo_exists():
                        self.interview_window.handle_event(event_type, data)

                elif event_type == "sessions_refresh":
                    self._refresh_sessions(data)

                elif event_type == "load_history":
                    if self.interview_window and self.interview_window.winfo_exists():
                        self.interview_window.handle_event(event_type, data)

            except queue.Empty:
                break

        self.after(50, self._process_queue)

    # ── Lifecycle ──────────────────────────────────────────────────

    def _on_closing(self):
        self.orchestrator.shutdown()
        self.destroy()
