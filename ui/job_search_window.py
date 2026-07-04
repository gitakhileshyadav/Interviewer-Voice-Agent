import asyncio
import threading
import webbrowser
import customtkinter as ctk

from core.agents.mcp_manager import ToolManager
from core.session_state import SessionState


class JobSearchWindow(ctk.CTkToplevel):
    def __init__(self, parent, orchestrator, session_state: SessionState):
        super().__init__(parent)
        self.title("Job Search")
        self.geometry("900x700")
        self.minsize(700, 500)

        self.orchestrator = orchestrator
        self.session_state = session_state
        self.tools = ToolManager()
        self._jobs: list[dict] = []
        self._details_fetched = False
        self._build_ui()
        self.focus()

    def _build_ui(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        # ── Search inputs ──
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=12, pady=(12, 4))
        top.grid_columnconfigure((0, 1, 2), weight=1)

        ctk.CTkLabel(top, text="Job Title:", font=ctk.CTkFont(size=11)).grid(row=0, column=0, sticky="w", padx=(0,4))
        self.title_entry = ctk.CTkEntry(top, placeholder_text="e.g. Software Engineer")
        self.title_entry.grid(row=1, column=0, sticky="ew", padx=(0, 4))

        ctk.CTkLabel(top, text="Location:", font=ctk.CTkFont(size=11)).grid(row=0, column=1, sticky="w", padx=(0,4))
        self.location_entry = ctk.CTkEntry(top, placeholder_text="e.g. Remote, New York")
        self.location_entry.grid(row=1, column=1, sticky="ew", padx=(0, 4))

        ctk.CTkLabel(top, text="Keywords:", font=ctk.CTkFont(size=11)).grid(row=0, column=2, sticky="w", padx=(0,4))
        self.keywords_entry = ctk.CTkEntry(top, placeholder_text="e.g. Python, AWS")
        self.keywords_entry.grid(row=1, column=2, sticky="ew")

        # ── Action buttons ──
        action = ctk.CTkFrame(self, fg_color="transparent")
        action.grid(row=1, column=0, sticky="ew", padx=12, pady=4)
        action.grid_columnconfigure(0, weight=1)

        self.search_btn = ctk.CTkButton(action, text="Search Jobs", height=30,
                                        fg_color="#0284C7", hover_color="#0369A1",
                                        command=self._on_search)
        self.search_btn.pack(side="left", padx=(0, 8))

        self.fetch_btn = ctk.CTkButton(action, text="Fetch Descriptions", height=30,
                                        fg_color="#7C3AED", hover_color="#6D28D9",
                                        command=self._on_fetch_details, state="disabled")
        self.fetch_btn.pack(side="left", padx=(0, 8))

        self.analyze_btn = ctk.CTkButton(action, text="Analyze Match", height=30,
                                         fg_color="#D97706", hover_color="#B45309",
                                         command=self._on_analyze, state="disabled")
        self.analyze_btn.pack(side="left")

        self.status_label = ctk.CTkLabel(action, text="", font=ctk.CTkFont(size=10, slant="italic"), text_color="#9CA3AF")
        self.status_label.pack(side="right", padx=(8,0))

        # ── Results area ──
        self.results_frame = ctk.CTkScrollableFrame(self)
        self.results_frame.grid(row=2, column=0, sticky="nsew", padx=12, pady=8)
        self.results_frame.grid_columnconfigure(0, weight=1)

        self._add_info("Enter a job title and click 'Search Jobs'")

    # ── Search ──

    def _on_search(self):
        title = self.title_entry.get().strip()
        if not title:
            self.status_label.configure(text="Please enter a job title")
            return

        location = self.location_entry.get().strip()
        keywords = self.keywords_entry.get().strip()
        query = f'{title} {keywords}'.strip()

        self.search_btn.configure(state="disabled", text="Searching...")
        self.fetch_btn.configure(state="disabled")
        self.analyze_btn.configure(state="disabled")
        self.status_label.configure(text="Searching SimplyHired...")
        self._clear_results()

        threading.Thread(target=self._do_search, args=(query, location), daemon=True).start()

    def _do_search(self, query: str, location: str):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            jobs = loop.run_until_complete(self.tools.search_jobs(query, location))
            self._jobs = jobs
            self.after(0, self._display_jobs)
        except Exception as e:
            self.after(0, lambda: self._add_info(f"Search error: {e}"))
        finally:
            loop.close()
            self.after(0, lambda: self.search_btn.configure(state="normal", text="Search Jobs"))

    def _display_jobs(self, show_details: bool = False):
        self._clear_results()
        if not self._jobs:
            self._add_info("No jobs found. Try different search terms.")
            self.status_label.configure(text="No results")
            return

        header = ctk.CTkLabel(self.results_frame, text=f"Found {len(self._jobs)} jobs",
                              font=ctk.CTkFont(size=12, weight="bold"))
        header.grid(row=0, column=0, sticky="w", pady=(0, 8))

        for i, job in enumerate(self._jobs):
            self._render_job_card(i, job, show_details=show_details)

        self.fetch_btn.configure(state="normal")
        if show_details:
            self.status_label.configure(text=f"{len(self._jobs)} jobs with descriptions loaded")
        else:
            self.status_label.configure(text=f"{len(self._jobs)} jobs found — click 'Fetch Descriptions' for full details")

    def _render_job_card(self, idx: int, job: dict, show_details: bool = False):
        card = ctk.CTkFrame(self.results_frame, fg_color=("#F3F4F6", "#1F2937"))
        card.grid(row=idx + 1, column=0, sticky="ew", pady=3)
        card.grid_columnconfigure(1, weight=1)

        # Checkbox
        var = ctk.BooleanVar(value=True)
        cb = ctk.CTkCheckBox(card, text="", variable=var, width=20)
        cb.grid(row=0, column=0, rowspan=3, padx=(8, 4), sticky="n")
        if not hasattr(self, '_selected_vars'):
            self._selected_vars = {}
        self._selected_vars[idx] = var

        # Title (clickable)
        title_lbl = ctk.CTkLabel(card, text=job.get("title", "Unknown"),
                                 font=ctk.CTkFont(size=12, weight="bold"),
                                 cursor="hand2")
        title_lbl.grid(row=0, column=1, sticky="w", pady=(6, 0))
        title_lbl.bind("<Button-1>", lambda e, u=job.get("url",""): self._open_url(u))

        # Company + Location
        meta = f'{job.get("company","")}  ·  {job.get("location","")}'
        ctk.CTkLabel(card, text=meta, font=ctk.CTkFont(size=10), text_color="#9CA3AF").grid(
            row=1, column=1, sticky="w")

        # Salary + Type + Remote
        extras = []
        if job.get("salary"):
            extras.append(job["salary"])
        if job.get("job_type"):
            extras.append(job["job_type"])
        if job.get("remote"):
            extras.append(job["remote"])
        if extras:
            ctk.CTkLabel(card, text="  |  ".join(extras), font=ctk.CTkFont(size=10),
                         text_color="#6B7280").grid(row=2, column=1, sticky="w", pady=(0, 2))

        # Requirements tags (bottom row)
        reqs = job.get("requirements", [])
        if reqs:
            req_frame = ctk.CTkFrame(card, fg_color="transparent")
            req_frame.grid(row=3, column=1, sticky="w", pady=(0, 6), padx=(0, 8))
            for r in reqs[:6]:
                tag = ctk.CTkLabel(req_frame, text=r, font=ctk.CTkFont(size=9),
                                   fg_color="#374151", text_color="#D1D5DB",
                                   corner_radius=4, padx=6, pady=1)
                tag.pack(side="left", padx=(0, 4))

        # Rating
        rating = job.get("rating", 0)
        if rating:
            stars = "★" * int(rating) + "☆" * (5 - int(rating))
            ctk.CTkLabel(card, text=f"{stars} ({rating})", font=ctk.CTkFont(size=9),
                         text_color="#FBBF24").grid(row=0, column=2, sticky="e", padx=(8, 8), pady=(6, 0))

        # Right-side buttons
        open_btn = ctk.CTkButton(card, text="Open", width=50, height=22,
                                 fg_color="#374151", hover_color="#4B5563",
                                 command=lambda u=job.get("url",""): self._open_url(u))
        open_btn.grid(row=0, column=3, sticky="e", padx=(4, 8))

        if show_details and job.get("description"):
            detail_btn = ctk.CTkButton(card, text="View Description", width=110, height=22,
                                       fg_color="#7C3AED", hover_color="#6D28D9",
                                       command=lambda i=idx: self._show_detail(i))
            detail_btn.grid(row=1, column=3, sticky="e", padx=(4, 8))

    # ── Fetch Descriptions ──

    def _on_fetch_details(self):
        idxs = [i for i, var in getattr(self, '_selected_vars', {}).items() if var.get()]
        if not idxs:
            self.status_label.configure(text="No jobs selected")
            return
        self.fetch_btn.configure(state="disabled", text="Fetching...")
        self.status_label.configure(text=f"Fetching descriptions for {len(idxs)} jobs...")
        threading.Thread(target=self._do_fetch, args=(idxs,), daemon=True).start()

    def _do_fetch(self, idxs: list[int]):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            for i in idxs:
                if i >= len(self._jobs):
                    continue
                job = self._jobs[i]
                details = loop.run_until_complete(self.tools.get_job_details(job["url"]))
                job["description"] = details.get("description", "")
                if details.get("title") and not job["title"].startswith(details["title"]):
                    job["title"] = details["title"]
            self.after(0, self._on_fetch_done)
        except Exception as e:
            self.after(0, lambda: self.status_label.configure(text=f"Fetch error: {e}"))
        finally:
            loop.close()
            self.after(0, lambda: self.fetch_btn.configure(state="normal", text="Fetch Descriptions"))

    def _on_fetch_done(self):
        desc_count = sum(1 for j in self._jobs if j.get("description"))
        self.status_label.configure(text=f"Descriptions loaded for {desc_count} jobs")
        self.analyze_btn.configure(state="normal")
        self._details_fetched = True
        self._display_jobs(show_details=True)

    def _show_detail(self, idx: int):
        if idx >= len(self._jobs):
            return
        job = self._jobs[idx]
        text = job.get("description", "No description available")
        self._clear_results()
        txt_box = ctk.CTkTextbox(self.results_frame, wrap="word", font=ctk.CTkFont(size=11))
        txt_box.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)
        self.results_frame.grid_rowconfigure(0, weight=1)
        txt_box.insert("0.0",
                       f"=== {job.get('title','')} at {job.get('company','')} ===\n\n{text}")
        txt_box.configure(state="disabled")

        back_btn = ctk.CTkButton(self.results_frame, text="← Back to results",
                                 fg_color="#374151", hover_color="#4B5563",
                                 command=lambda: self._display_jobs(show_details=self._details_fetched))
        back_btn.grid(row=1, column=0, sticky="w", pady=4)

    # ── Analyze ──

    def _on_analyze(self):
        if not self.session_state.merged_doc_text:
            self.status_label.configure(text="No resume uploaded — upload in Dashboard first")
            return

        jobs_with_desc = [j for j in self._jobs if j.get("description")]
        if not jobs_with_desc:
            self.status_label.configure(text="Fetch descriptions first")
            return

        self.analyze_btn.configure(state="disabled", text="Analyzing...")
        self.status_label.configure(text="Evaluating job fit against your resume...")
        threading.Thread(target=self._do_analyze, daemon=True).start()

    def _do_analyze(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            jobs_text = ""
            for j in self._jobs:
                if j.get("description"):
                    jobs_text += (
                        f"\n---\nTitle: {j['title']}\n"
                        f"Company: {j.get('company','')}\n"
                        f"Location: {j.get('location','')}\n"
                        f"Salary: {j.get('salary','')}\n"
                        f"Description:\n{j['description'][:800]}\n"
                    )

            prompt = (
                "You are a career coach. Analyze each job below against the candidate's resume.\n"
                "For each job, rate the match as HIGH, MEDIUM, or LOW and explain why.\n"
                "Focus on: skills match, experience level, required technologies, and any gaps.\n"
                "Recommend the top 3 jobs that best fit the candidate.\n\n"
                f"Candidate Resume:\n{self.session_state.merged_doc_text[:2000]}\n\n"
                f"Jobs:\n{jobs_text}"
            )
            from core.brain import Brain
            brain = Brain()
            analysis = loop.run_until_complete(
                brain.direct_query(prompt, max_tokens=1000, temperature=0.3)
            )
            self.after(0, lambda: self._show_analysis(analysis))
        except Exception as e:
            self.after(0, lambda: self.status_label.configure(text=f"Analysis error: {e}"))
        finally:
            loop.close()
            self.after(0, lambda: self.analyze_btn.configure(state="normal", text="Analyze Match"))

    def _show_analysis(self, text: str):
        self._clear_results()
        txt_box = ctk.CTkTextbox(self.results_frame, wrap="word", font=ctk.CTkFont(size=11))
        txt_box.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)
        self.results_frame.grid_rowconfigure(0, weight=1)
        txt_box.insert("0.0", "=== Match Analysis ===\n\n" + text)
        txt_box.configure(state="disabled")

        back_btn = ctk.CTkButton(self.results_frame, text="← Back to results",
                                 fg_color="#374151", hover_color="#4B5563",
                                 command=lambda: self._display_jobs(show_details=self._details_fetched))
        back_btn.grid(row=1, column=0, sticky="w", pady=4)

        self.status_label.configure(text="Analysis complete")

    # ── Helpers ──

    def _open_url(self, url: str):
        if url:
            webbrowser.open(url)

    def _clear_results(self):
        for w in self.results_frame.winfo_children():
            w.destroy()
        self.results_frame.grid_rowconfigure(0, weight=0)

    def _add_info(self, text: str):
        self._clear_results()
        lbl = ctk.CTkLabel(self.results_frame, text=text,
                           font=ctk.CTkFont(size=11, slant="italic"),
                           text_color="#9CA3AF")
        lbl.grid(row=0, column=0, padx=8, pady=8)

    def __del__(self):
        try:
            self.tools.close()
        except Exception:
            pass
