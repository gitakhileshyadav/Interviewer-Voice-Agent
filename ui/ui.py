"""
ui/ui.py
========
CustomTkinter UI implementation for the Engineering Interview Coach.
Designed to run on the main GUI thread, while handling asynchronous backend
tasks via a thread-safe message queue.
"""

import os
import queue
import tkinter as tk
from tkinter import filedialog
import customtkinter as ctk
from core.orchestrator import Orchestrator

# Configure CTk appearance
ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

class InterviewCoachUI(ctk.CTk):
    def __init__(self):
        super().__init__()
        
        self.title("Interview Coach")
        self.geometry("760x520")
        self.minsize(640, 420)
        
        # Thread-safe queue for UI updates
        self.update_queue = queue.Queue()
        
        # Start orchestrator
        self.orchestrator = Orchestrator(self.queue_ui_update)
        self.orchestrator.start()
        
        # Create UI components
        self.setup_layout()
        
        # Start checking queue for background events
        self.after(50, self.process_queue)
        
        # Create initial default session
        self.orchestrator.create_new_session("Initial Session")
        
        # Handle close cleanly
        self.protocol("WM_DELETE_WINDOW", self.on_closing)

    def queue_ui_update(self, event_type, data):
        """Thread-safe callback used by Orchestrator to queue GUI modifications."""
        self.update_queue.put((event_type, data))

    def setup_layout(self):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # --- SIDEBAR ---
        self.sidebar_frame = ctk.CTkFrame(self, width=170, corner_radius=0)
        self.sidebar_frame.grid(row=0, column=0, sticky="nsew")
        self.sidebar_frame.grid_rowconfigure(6, weight=1)

        ctk.CTkLabel(self.sidebar_frame, text="COACH",
            font=ctk.CTkFont(size=14, weight="bold")
        ).grid(row=0, column=0, padx=14, pady=(14, 4))

        self.new_session_btn = ctk.CTkButton(
            self.sidebar_frame, text="+ New Session", height=28,
            command=self.on_new_session_click
        )
        self.new_session_btn.grid(row=1, column=0, padx=14, pady=(0, 6), sticky="ew")

        self.start_interview_btn = ctk.CTkButton(
            self.sidebar_frame, text="Start Interview", height=28,
            fg_color="#059669", hover_color="#047857",
            command=self.on_start_interview_click, state="disabled"
        )
        self.start_interview_btn.grid(row=2, column=0, padx=14, pady=(0, 6), sticky="ew")

        self.upload_btn = ctk.CTkButton(
            self.sidebar_frame, text="Upload Doc", height=28,
            fg_color="#2b2b2b", hover_color="#3b3b3b",
            command=self.on_upload_click
        )
        self.upload_btn.grid(row=3, column=0, padx=14, pady=(0, 6), sticky="ew")

        self.research_btn = ctk.CTkButton(
            self.sidebar_frame, text="Research & Analyze", height=28,
            fg_color="#6366F1", hover_color="#4F46E5",
            command=self.on_research_click, state="disabled"
        )
        self.research_btn.grid(row=4, column=0, padx=14, pady=(0, 6), sticky="ew")

        self.history_label = ctk.CTkLabel(
            self.sidebar_frame, text="Sessions",
            font=ctk.CTkFont(size=10, weight="bold")
        )
        self.history_label.grid(row=5, column=0, padx=14, pady=(8, 2), sticky="w")

        self.history_buttons_frame = ctk.CTkFrame(self.sidebar_frame, fg_color="transparent")
        self.history_buttons_frame.grid(row=6, column=0, padx=8, pady=2, sticky="nsew")
        self.session_buttons = []

        # Compact status bar at bottom
        self.status_bar = ctk.CTkLabel(
            self.sidebar_frame, text="Checking...",
            font=ctk.CTkFont(size=10),
            fg_color="#1E1E24", corner_radius=6,
            anchor="w", padx=8, pady=4
        )
        self.status_bar.grid(row=7, column=0, padx=10, pady=10, sticky="sew")

        # --- MAIN ---
        self.main_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.main_frame.grid(row=0, column=1, sticky="nsew", padx=8, pady=8)
        self.main_frame.grid_rowconfigure(1, weight=1)
        self.main_frame.grid_columnconfigure(0, weight=1)

        # Top bar
        self.top_bar = ctk.CTkFrame(self.main_frame, height=32, fg_color="transparent")
        self.top_bar.grid(row=0, column=0, sticky="ew", pady=(0, 6))

        self.session_title = ctk.CTkLabel(
            self.top_bar,
            text="Session: Initial Session",
            font=ctk.CTkFont(size=12, weight="bold")
        )
        self.session_title.pack(side="left")

        self.timer_label = ctk.CTkLabel(
            self.top_bar, text="",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#22C55E"
        )
        self.timer_label.pack(side="left", padx=8)

        self.state_indicator = ctk.CTkLabel(
            self.top_bar, text="IDLE",
            font=ctk.CTkFont(size=10, weight="bold"),
            fg_color="#3A3A3A", corner_radius=4, padx=6, pady=1
        )
        self.state_indicator.pack(side="right")

        self.voice_instruction_lbl = ctk.CTkLabel(
            self.top_bar, text="Upload a document",
            font=ctk.CTkFont(size=11), text_color="#9CA3AF"
        )
        self.voice_instruction_lbl.pack(side="left", padx=12)

        # Chat area
        self.chat_container = ctk.CTkScrollableFrame(self.main_frame)
        self.chat_container.grid(row=1, column=0, sticky="nsew")

        self.current_stream_bubble = None
        self.current_stream_text = ""

        # Bottom input row
        self.input_frame = ctk.CTkFrame(self.main_frame, fg_color="transparent")
        self.input_frame.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        self.input_frame.grid_columnconfigure(0, weight=1)

        self.text_entry = ctk.CTkEntry(
            self.input_frame,
            placeholder_text="Type a message..."
        )
        self.text_entry.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.text_entry.bind("<Return>", lambda e: self.on_send_click())

        self.send_btn = ctk.CTkButton(
            self.input_frame, text="Send", width=60, height=30,
            command=self.on_send_click
        )
        self.send_btn.grid(row=0, column=1, padx=(0, 6))

        self.interrupt_btn = ctk.CTkButton(
            self.input_frame, text="Stop", width=60, height=30,
            fg_color="#D90429", hover_color="#EF233C",
            command=self.on_interrupt_click
        )
        self.interrupt_btn.grid(row=0, column=2)

    # --- Actions ---
    def on_send_click(self):
        text = self.text_entry.get().strip()
        if text:
            self.orchestrator.handle_text_submit(text)
            self.text_entry.delete(0, tk.END)

    def on_interrupt_click(self):
        self.orchestrator.trigger_interrupt()

    def on_start_interview_click(self):
        self.orchestrator.start_interview()
        self.start_interview_btn.configure(state="disabled", text="▶ Interview Started")

    def on_research_click(self):
        self.orchestrator.re_run_research()

    def on_upload_click(self):
        file_path = filedialog.askopenfilename(
            filetypes=[("Documents", "*.pdf *.txt *.docx"), ("All Files", "*.*")]
        )
        if file_path:
            text = self.extract_text_from_file(file_path)
            if text:
                self.orchestrator.set_document_context(text)

    def extract_text_from_file(self, file_path: str) -> str:
        ext = os.path.splitext(file_path)[1].lower()
        try:
            if ext == ".txt":
                with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                    return f.read()
            elif ext == ".pdf":
                import fitz  # PyMuPDF
                doc = fitz.open(file_path)
                text = ""
                for page in doc:
                    text += page.get_text()
                return text
            elif ext == ".docx":
                import docx
                doc = docx.Document(file_path)
                return "\n".join([p.text for p in doc.paragraphs])
        except Exception as e:
            self.add_system_msg(f"Failed to parse document: {e}")
        return ""

    def on_new_session_click(self):
        dialog = ctk.CTkInputDialog(text="Enter Session Topic:", title="New Coaching Session")
        title = dialog.get_input()
        if title:
            self.orchestrator.create_new_session(title)

    def on_session_select(self, session_id, title):
        self.session_title.configure(text=f"Session: {title}")
        self.orchestrator.select_session(session_id)

    # --- Message display rendering ---
    def add_chat_bubble(self, role, content):
        bubble_frame = ctk.CTkFrame(self.chat_container, fg_color="transparent")
        bubble_frame.pack(fill="x", padx=4, pady=3, anchor="w")

        is_user = role == "user"
        bg_color = "#1F2937" if is_user else "#111827"
        label = f"You:\n{content}" if is_user else f"Coach:\n{content}"

        bubble = ctk.CTkLabel(
            bubble_frame, text=label,
            fg_color=bg_color, text_color="#E5E7EB",
            font=ctk.CTkFont(size=11),
            justify="left", anchor="w",
            corner_radius=8, padx=10, pady=6,
            wraplength=400
        )
        bubble.pack(side="right" if is_user else "left", padx=6)

        self.chat_container._parent_canvas.yview_moveto(1.0)

    def add_system_msg(self, text):
        lbl = ctk.CTkLabel(
            self.chat_container, text=text,
            text_color="#6B7280",
            font=ctk.CTkFont(size=9, slant="italic")
        )
        lbl.pack(fill="x", pady=1)

    # --- Async-to-UI Queue processing loop ---
    def process_queue(self):
        while not self.update_queue.empty():
            try:
                event_type, data = self.update_queue.get_nowait()
                
                if event_type == "status":
                    parts = [f"🧠{data['cloud']}", f"🎤{data['stt']}", f"🔊{data['tts']}"]
                    if "embed" in data:
                        parts.append(f"📄{data['embed']}")
                    self.status_bar.configure(text=" | ".join(parts))
                    
                elif event_type == "state_change":
                    self.state_indicator.configure(text=data)
                    # Update status coloring based on state
                    colors = {
                        "IDLE": "#3A3A3A",
                        "DOCUMENTS_READY": "#F59E0B",
                        "RESEARCHING": "#6366F1",
                        "INTERVIEW_ACTIVE": "#22C55E",
                        "LISTENING": "#22C55E",
                        "RECORDING": "#EF233C",
                        "THINKING": "#EAB308",
                        "SPEAKING": "#3B82F6",
                        "FEEDBACK": "#8B5CF6"
                    }
                    self.state_indicator.configure(fg_color=colors.get(data, "#3A3A3A"))
                    
                    # Update dynamic voice instruction banner text and color
                    banner_configs = {
                        "IDLE": ("Upload a document to begin", "#9CA3AF"),
                        "DOCUMENTS_READY": ("Ready — click Start", "#F59E0B"),
                        "RESEARCHING": ("Researching...", "#6366F1"),
                        "INTERVIEW_ACTIVE": ("First question...", "#22C55E"),
                        "LISTENING": ("Mic on — speak now", "#22C55E"),
                        "RECORDING": ("Listening...", "#EF233C"),
                        "THINKING": ("Thinking...", "#EAB308"),
                        "SPEAKING": ("Speaking — say to stop", "#3B82F6"),
                        "FEEDBACK": ("Generating feedback...", "#8B5CF6")
                    }
                    text, color = banner_configs.get(data, ("Mic active", "#22C55E"))
                    self.voice_instruction_lbl.configure(text=text, text_color=color)
                    
                elif event_type == "add_message":
                    self.add_chat_bubble(data["role"], data["content"])
                    
                elif event_type == "add_system_message":
                    self.add_system_msg(data)

                elif event_type == "documents_loaded":
                    self.start_interview_btn.configure(state="normal")
                    self.research_btn.configure(state="normal")

                elif event_type == "research_complete":
                    self.research_btn.configure(state="normal")
                    
                elif event_type == "interview_start":
                    total = data.get("total_seconds", 1800)
                    mins = total // 60
                    self.timer_label.configure(text=f"⏱ {mins}:00")
                    
                elif event_type == "timer_tick":
                    remaining = data
                    mins = remaining // 60
                    secs = remaining % 60
                    self.timer_label.configure(text=f"⏱ {mins:02d}:{secs:02d}")
                    # Flash red when under 2 minutes
                    if remaining <= 120:
                        self.timer_label.configure(text_color="#EF4444")
                    elif remaining <= 300:
                        self.timer_label.configure(text_color="#F59E0B")
                        
                elif event_type == "timer_expired":
                    self.timer_label.configure(text="⏱ 00:00", text_color="#EF4444")
                    self.start_interview_btn.configure(state="disabled", text="▶ Time's Up")
                    
                elif event_type == "add_message_stream_start":
                    self.current_stream_text = ""
                    self.stream_bubble_frame = ctk.CTkFrame(self.chat_container, fg_color="transparent")
                    self.stream_bubble_frame.pack(fill="x", padx=4, pady=3, anchor="w")
                    self.current_stream_bubble = ctk.CTkLabel(
                        self.stream_bubble_frame, text="Coach:\n",
                        fg_color="#111827", text_color="#E5E7EB",
                        font=ctk.CTkFont(size=11),
                        justify="left", anchor="w",
                        corner_radius=8, padx=10, pady=6,
                        wraplength=400
                    )
                    self.current_stream_bubble.pack(side="left", padx=6)

                elif event_type == "add_message_stream_chunk":
                    if self.current_stream_bubble:
                        self.current_stream_text += data
                        self.current_stream_bubble.configure(
                            text=f"Coach:\n{self.current_stream_text}"
                        )
                        self.chat_container._parent_canvas.yview_moveto(1.0)
                        
                elif event_type == "sessions_refresh":
                    # Clear past buttons
                    for btn in self.session_buttons:
                        btn.destroy()
                    self.session_buttons = []
                    
                    # Redraw new buttons
                    for i, s in enumerate(data):
                        title = s["title"]
                        sid = s["session_id"]
                        btn = ctk.CTkButton(
                            self.history_buttons_frame,
                            text=title[:25],
                            fg_color="#2b2b2b",
                            hover_color="#3b3b3b",
                            command=lambda s_id=sid, t=title: self.on_session_select(s_id, t)
                        )
                        btn.pack(fill="x", pady=3)
                        self.session_buttons.append(btn)
                        
                elif event_type == "load_history":
                    # Clear chat window items
                    for widget in self.chat_container.winfo_children():
                        widget.destroy()
                    
                    # Render loaded rows
                    for item in data:
                        self.add_chat_bubble(item["role"], item["content"])

                    # Reset interview controls
                    self.timer_label.configure(text="")
                    self.start_interview_btn.configure(
                        state="disabled", text="▶ Start Interview"
                    )
                        
            except queue.Empty:
                break
                
        # Register next check
        self.after(50, self.process_queue)

    def on_closing(self):
        self.orchestrator.shutdown()
        self.destroy()

if __name__ == "__main__":
    app = InterviewCoachUI()
    app.mainloop()
