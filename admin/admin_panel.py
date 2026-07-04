"""
admin/admin_panel.py
====================
Standalone admin dashboard — launched as a separate process.
Reads from admin_logs.db to display agent performance, user activity, and logs.
"""

import sys
import os
import logging
from datetime import datetime, timezone
from typing import Optional

import customtkinter as ctk

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from admin.log_database import AdminLogDB
from admin.log_agent import LogAgent

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")


class AdminPanel(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Admin Dashboard - Agent Performance")
        self.geometry("1200x800")
        self.minsize(900, 600)

        self.db = AdminLogDB()
        self.db.connect()
        self.log_agent = LogAgent(self.db)

        self._build_ui()
        self._refresh_data()
        self.after(10000, self._auto_refresh)
        self.protocol("WM_DELETE_WINDOW", self._on_closing)

    def _build_ui(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        # Top bar
        top = ctk.CTkFrame(self, fg_color="transparent", height=40)
        top.grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 4))
        top.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(top, text="Admin Dashboard",
                     font=ctk.CTkFont(size=20, weight="bold")
                     ).grid(row=0, column=0, sticky="w")

        self.refresh_btn = ctk.CTkButton(top, text="Refresh", width=80, height=28,
                                         command=self._refresh_data)
        self.refresh_btn.grid(row=0, column=2, padx=(8, 0))

        self.analyze_btn = ctk.CTkButton(top, text="Run Log Analysis", width=120, height=28,
                                         fg_color="#8B5CF6", hover_color="#7C3AED",
                                         command=self._run_analysis)
        self.analyze_btn.grid(row=0, column=3, padx=(8, 0))

        # Tab view
        self.tab_view = ctk.CTkTabview(self)
        self.tab_view.grid(row=1, column=0, sticky="nsew", padx=16, pady=8)

        self.tab_dashboard = self.tab_view.add("Dashboard")
        self.tab_logs = self.tab_view.add("Agent Logs")
        self.tab_perf = self.tab_view.add("Performance")
        self.tab_activity = self.tab_view.add("User Activity")

        self._build_dashboard_tab()
        self._build_logs_tab()
        self._build_perf_tab()
        self._build_activity_tab()

        # Status bar
        self.status_bar = ctk.CTkLabel(self, text="Ready",
                                       font=ctk.CTkFont(size=10, slant="italic"),
                                       text_color="#6B7280", anchor="w")
        self.status_bar.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 8))

    def _build_dashboard_tab(self):
        tab = self.tab_dashboard
        tab.grid_columnconfigure((0, 1, 2, 3), weight=1)
        tab.grid_rowconfigure(2, weight=1)

        # Stat cards
        self.stat_frames = {}
        for i, (label, color) in enumerate([
            ("Total Logs", "#059669"), ("Errors", "#EF4444"),
            ("Active Sessions", "#0284C7"), ("Agents", "#D97706"),
        ]):
            frame = ctk.CTkFrame(tab, corner_radius=8, border_width=1, border_color="#2D2D2D")
            frame.grid(row=0, column=i, padx=6, pady=8, sticky="nsew")
            ctk.CTkLabel(frame, text=label, font=ctk.CTkFont(size=11),
                         text_color="#9CA3AF").pack(pady=(8, 2))
            val = ctk.CTkLabel(frame, text="--", font=ctk.CTkFont(size=28, weight="bold"),
                               text_color=color)
            val.pack(pady=(0, 8))
            self.stat_frames[label] = val

        # Recent analysis area
        ctk.CTkLabel(tab, text="Log Analysis Report",
                     font=ctk.CTkFont(size=13, weight="bold")
                     ).grid(row=1, column=0, columnspan=4, sticky="w", pady=(12, 4))

        self.report_text = ctk.CTkTextbox(tab, wrap="word", font=ctk.CTkFont(size=11))
        self.report_text.grid(row=2, column=0, columnspan=4, sticky="nsew", padx=4, pady=4)
        self.report_text.insert("0.0", "Click 'Run Log Analysis' to generate a report.")

    def _build_logs_tab(self):
        tab = self.tab_logs
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(1, weight=1)

        # Filter
        filter_frame = ctk.CTkFrame(tab, fg_color="transparent")
        filter_frame.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        ctk.CTkLabel(filter_frame, text="Filter:").pack(side="left", padx=(0, 4))

        self.log_filter = ctk.CTkOptionMenu(filter_frame,
                                             values=["ALL", "INFO", "WARNING", "ERROR", "CRITICAL"],
                                             command=lambda _: self._refresh_logs())
        self.log_filter.pack(side="left")

        ctk.CTkLabel(filter_frame, text="  Max:").pack(side="left", padx=(8, 4))
        self.log_limit = ctk.CTkOptionMenu(filter_frame,
                                            values=["50", "100", "200", "500"],
                                            command=lambda _: self._refresh_logs())
        self.log_limit.pack(side="left")

        self.log_text = ctk.CTkTextbox(tab, wrap="word", font=ctk.CTkFont(size=10))
        self.log_text.grid(row=1, column=0, sticky="nsew", padx=4, pady=4)

    def _build_perf_tab(self):
        tab = self.tab_perf
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(0, weight=1)

        self.perf_text = ctk.CTkTextbox(tab, wrap="word", font=ctk.CTkFont(size=11))
        self.perf_text.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)

    def _build_activity_tab(self):
        tab = self.tab_activity
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(0, weight=1)

        self.activity_text = ctk.CTkTextbox(tab, wrap="word", font=ctk.CTkFont(size=11))
        self.activity_text.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)

    def _refresh_data(self):
        self.status_bar.configure(text="Refreshing...")

        try:
            # Stats
            total = self.db.get_log_count()
            errors = len(self.db.get_error_summary(limit=1000))
            activity = self.db.get_user_activity()
            stats = self.db.get_agent_stats()

            self.stat_frames["Total Logs"].configure(text=str(total))
            self.stat_frames["Errors"].configure(text=str(errors))
            self.stat_frames["Active Sessions"].configure(text=str(len(activity)))
            unique_loggers = len(set(s["logger"] for s in stats))
            self.stat_frames["Agents"].configure(text=str(unique_loggers))

            # Logs
            self._refresh_logs()

            # Perf
            self._refresh_perf(stats)

            # Activity
            self._refresh_activity(activity)

            self.status_bar.configure(text=f"Last refreshed: {datetime.now().strftime('%H:%M:%S')} | {total} total log entries")
        except Exception as e:
            self.status_bar.configure(text=f"Refresh error: {e}")

    def _refresh_logs(self):
        try:
            level = self.log_filter.get()
            limit = int(self.log_limit.get())
            logs = self.db.get_recent_logs(limit=limit, level=None if level == "ALL" else level)

            self.log_text.delete("0.0", "end")
            for log in reversed(logs):
                line = f"[{log['timestamp']}] [{log['level']:>8}] {log['logger']}: {log['message'][:200]}\n"
                self.log_text.insert("end", line)
                if log['level'] in ('ERROR', 'CRITICAL'):
                    self.log_text.tag_add("err", f"end-{len(line)+1}c", "end-1c")
        except Exception as e:
            self.log_text.insert("0.0", f"Error loading logs: {e}")

    def _refresh_perf(self, stats):
        self.perf_text.delete("0.0", "end")
        if not stats:
            self.perf_text.insert("0.0", "No performance data available.")
            return

        self.perf_text.insert("0.0", "Agent Performance Summary\n" + "=" * 40 + "\n\n")
        current_logger = ""
        for s in stats:
            if s["logger"] != current_logger:
                current_logger = s["logger"]
                self.perf_text.insert("end", f"\n{current_logger}:\n")
            self.perf_text.insert("end", f"  [{s['level']}] {s['count']} entries\n")

    def _refresh_activity(self, activity):
        self.activity_text.delete("0.0", "end")
        if not activity:
            self.activity_text.insert("0.0", "No user activity recorded.")
            return

        self.activity_text.insert("0.0", "User Activity Summary\n" + "=" * 40 + "\n\n")
        for a in activity[:20]:
            self.activity_text.insert("end",
                f"Session: {a['session_id'][:8]}...\n"
                f"  Actions: {a['actions']}\n"
                f"  First: {a['first_seen']}\n"
                f"  Last:  {a['last_seen']}\n\n"
            )

    def _run_analysis(self):
        self.analyze_btn.configure(state="disabled", text="Analyzing...")
        self.status_bar.configure(text="Running LLM log analysis...")
        self.report_text.delete("0.0", "end")
        self.report_text.insert("0.0", "Analyzing logs (this may take a moment)...")

        import asyncio
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            report = loop.run_until_complete(self.log_agent.generate_daily_report(days=7))
            self.report_text.delete("0.0", "end")
            self.report_text.insert("0.0", report)
            self.status_bar.configure(text="Log analysis complete")
        except Exception as e:
            self.report_text.delete("0.0", "end")
            self.report_text.insert("0.0", f"Analysis failed: {e}")
        finally:
            loop.close()
            self.analyze_btn.configure(state="normal", text="Run Log Analysis")

    def _auto_refresh(self):
        self._refresh_data()
        if self.winfo_exists():
            self.after(15000, self._auto_refresh)

    def _on_closing(self):
        self.db.close()
        self.destroy()


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    app = AdminPanel()
    app.mainloop()
