import asyncio
import threading
import customtkinter as ctk

from core.session_state import SessionState
from core.agents import run_research_pipeline


class AnalysisWindow(ctk.CTkToplevel):
    def __init__(self, parent, orchestrator, session_state: SessionState):
        super().__init__(parent)
        self.title("Resume Analysis & Recommendations")
        self.geometry("800x600")
        self.minsize(600, 400)

        self.orchestrator = orchestrator
        self.session_state = session_state
        self._textboxes: dict[str, ctk.CTkTextbox] = {}
        self._build_ui()

        if self.session_state.merged_doc_text and not self.session_state.resume_analysis:
            self._run_analysis()
        else:
            self._display_results()

        self.focus()

    def _build_ui(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=12, pady=(12, 4))
        top.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(top, text="Resume Analysis & Recommendations",
                     font=ctk.CTkFont(size=16, weight="bold")
                     ).grid(row=0, column=0, sticky="w")

        self.run_btn = ctk.CTkButton(top, text="Run Analysis", height=28,
                                     fg_color="#6366F1", hover_color="#4F46E5",
                                     command=self._run_analysis)
        self.run_btn.grid(row=0, column=1, padx=(8, 0))

        self.report_btn = ctk.CTkButton(top, text="Generate Report", height=28,
                                        fg_color="#D97706", hover_color="#B45309",
                                        command=self._generate_report, state="disabled")
        self.report_btn.grid(row=0, column=2, padx=(4, 0))

        self.tab_view = ctk.CTkTabview(self)
        self.tab_view.grid(row=1, column=0, sticky="nsew", padx=12, pady=8)

        self.tab_skills = self.tab_view.add("Skills & Experience")
        self.tab_gaps = self.tab_view.add("Gaps vs JD")
        self.tab_research = self.tab_view.add("Research")
        self.tab_recommend = self.tab_view.add("Recommendations")

        self._setup_tab(self.tab_skills, "skills")
        self._setup_tab(self.tab_gaps, "gaps")
        self._setup_tab(self.tab_research, "research")
        self._setup_tab(self.tab_recommend, "recommend")

        self.status_label = ctk.CTkLabel(self, text="",
                                         font=ctk.CTkFont(size=10, slant="italic"),
                                         text_color="#9CA3AF")
        self.status_label.grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 8))

    def _setup_tab(self, tab, key: str):
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(0, weight=1)
        textbox = ctk.CTkTextbox(tab, wrap="word", font=ctk.CTkFont(size=11))
        textbox.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)
        self._textboxes[key] = textbox

    def _run_analysis(self):
        if not self.session_state.merged_doc_text:
            self.status_label.configure(text="No documents loaded. Upload resume and JD first.")
            return

        self.run_btn.configure(state="disabled", text="Analyzing...")
        self.report_btn.configure(state="disabled")
        self.status_label.configure(text="Running multi-agent analysis pipeline...")

        def background():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                result = loop.run_until_complete(run_research_pipeline(
                    resume_text=self.session_state.resume_text,
                    job_description_text=self.session_state.job_description_text,
                ))
                self.session_state.resume_analysis = result.resume_analysis
                self.session_state.research_briefing = result.briefing
                self.after(0, self._display_results)
            except Exception as e:
                self.after(0, lambda: self.status_label.configure(text=f"Analysis failed: {e}"))
            finally:
                loop.close()
                self.after(0, lambda: self.run_btn.configure(state="normal", text="Run Analysis"))

        threading.Thread(target=background, daemon=True).start()

    def _display_results(self):
        analysis = self.session_state.resume_analysis
        briefing = self.session_state.research_briefing

        if not analysis:
            self.status_label.configure(text="No analysis results available. Click 'Run Analysis'.")
            return

        tb = self._textboxes["skills"]
        tb.delete("0.0", "end")
        tb.insert("0.0", f"Skills ({len(analysis.skills)}):\n" + "\n".join(f"  • {s}" for s in analysis.skills) if analysis.skills else "No skills extracted")
        tb.insert("end", f"\n\nExperience: {analysis.experience_years or 'N/A'} years\n")
        tb.insert("end", f"\nEducation:\n" + "\n".join(f"  • {e}" for e in analysis.education) if analysis.education else "")
        tb.insert("end", f"\n\nProjects:\n" + "\n".join(f"  • {p}" for p in analysis.projects) if analysis.projects else "")
        tb.insert("end", f"\n\nKey Strengths:\n" + "\n".join(f"  • {s}" for s in analysis.key_strengths) if analysis.key_strengths else "")

        tb2 = self._textboxes["gaps"]
        tb2.delete("0.0", "end")
        if analysis.gaps_vs_jd:
            tb2.insert("0.0", "\n".join(f"  ⚠ {g}" for g in analysis.gaps_vs_jd))
        else:
            tb2.insert("0.0", "No gaps identified (or no job description loaded)")

        tb3 = self._textboxes["research"]
        tb3.delete("0.0", "end")
        if analysis.company_mentions:
            tb3.insert("0.0", "Companies:\n" + "\n".join(f"  • {c}" for c in analysis.company_mentions))
        if analysis.github_links:
            tb3.insert("end", f"\n\nGitHub Links:\n" + "\n".join(f"  • {g}" for g in analysis.github_links))
        if analysis.other_links:
            tb3.insert("end", f"\n\nOther Links:\n" + "\n".join(f"  • {l}" for l in analysis.other_links))
        if not analysis.company_mentions and not analysis.github_links:
            tb3.insert("0.0", "No research targets found in resume")

        self._display_recommendations(briefing)
        self.report_btn.configure(state="normal")
        self.status_label.configure(text=f"Analysis complete — {len(analysis.skills)} skills, {len(analysis.gaps_vs_jd)} gaps identified")

    def _display_recommendations(self, briefing):
        tb4 = self._textboxes["recommend"]
        tb4.delete("0.0", "end")

        if not briefing:
            tb4.insert("0.0", "Run analysis first to generate recommendations.")
            return

        lines = []
        lines.append("=" * 50)
        lines.append("CANDIDATE PROFILE")
        lines.append("=" * 50)
        lines.append(briefing.candidate_profile or "N/A")

        if briefing.key_skills:
            lines.append(f"\nKEY SKILLS ({len(briefing.key_skills)})")
            lines.append("-" * 50)
            for s in briefing.key_skills:
                lines.append(f"  ✓ {s}")

        if briefing.experience_highlights:
            lines.append(f"\nEXPERIENCE HIGHLIGHTS")
            lines.append("-" * 50)
            for h in briefing.experience_highlights:
                lines.append(f"  • {h}")

        if briefing.gaps_to_probe:
            lines.append(f"\nGAPS TO ADDRESS")
            lines.append("-" * 50)
            for g in briefing.gaps_to_probe:
                lines.append(f"  ⚠ {g}")

        if briefing.recommended_focus_areas:
            lines.append(f"\nRECOMMENDED FOCUS AREAS")
            lines.append("-" * 50)
            for f in briefing.recommended_focus_areas:
                lines.append(f"  ➤ {f}")

        if briefing.company_research:
            lines.append(f"\nCOMPANY RESEARCH")
            lines.append("-" * 50)
            for c in briefing.company_research:
                lines.append(f"  • {c.name}")
                if c.description:
                    lines.append(f"    {c.description[:200]}")

        if briefing.github_repos:
            lines.append(f"\nGITHUB REPOSITORY ANALYSIS")
            lines.append("-" * 50)
            for r in briefing.github_repos:
                lang = f" ({r.language})" if r.language else ""
                stars = f" [{r.stars}★]" if r.stars else ""
                lines.append(f"  • {r.name}{lang}{stars}")
                if r.description:
                    lines.append(f"    {r.description[:150]}")

        if briefing.interview_questions_suggestions:
            lines.append(f"\nINTERVIEW QUESTIONS TO EXPECT")
            lines.append("-" * 50)
            for q in briefing.interview_questions_suggestions:
                lines.append(f"  ? {q}")

        tb4.insert("0.0", "\n".join(lines))
        tb4.insert("end", "\n\nClick 'Generate Report' for a comprehensive market-aligned Job Fit Report.")

    def _generate_report(self):
        analysis = self.session_state.resume_analysis
        briefing = self.session_state.research_briefing
        if not analysis:
            self.status_label.configure(text="Run analysis first.")
            return

        self.report_btn.configure(state="disabled", text="Generating...")
        self.status_label.configure(text="Generating comprehensive Job Fit Report...")

        threading.Thread(target=self._do_generate_report, daemon=True).start()

    def _do_generate_report(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            analysis = self.session_state.resume_analysis
            briefing = self.session_state.research_briefing

            # Build company context from briefing
            company_lines = []
            if briefing and briefing.company_research:
                for c in briefing.company_research:
                    company_lines.append(f"  - {c.name}: {c.description or 'N/A'}")

            repo_lines = []
            if briefing and briefing.github_repos:
                for r in briefing.github_repos:
                    repo_lines.append(f"  - {r.name} ({r.language}, {r.stars}★): {r.description or ''}")

            prompt = (
                "You are a Senior Career Advisor. Analyze the candidate's resume against the job description "
                "and all research data, then produce a structured Job Fit Report.\n\n"
                f"CANDIDATE RESUME:\n{self.session_state.resume_text[:3000]}\n\n"
                f"JOB DESCRIPTION:\n{self.session_state.job_description_text[:3000]}\n\n"
                f"EXTRACTED SKILLS:\n" + "\n".join(f"  • {s}" for s in (analysis.skills or [])) +
                f"\n\nEXPERIENCE: {analysis.experience_years or 'N/A'} years" +
                f"\nEDUCATION:\n" + "\n".join(f"  • {e}" for e in (analysis.education or [])) +
                f"\n\nGAPS IDENTIFIED:\n" + "\n".join(f"  ⚠ {g}" for g in (analysis.gaps_vs_jd or [])) +
                f"\n\nKEY STRENGTHS:\n" + "\n".join(f"  • {s}" for s in (analysis.key_strengths or [])) +
                f"\n\nCOMPANY RESEARCH:\n" + "\n".join(company_lines) +
                f"\n\nGITHUB REPOS:\n" + "\n".join(repo_lines) +
                "\n\nProduce a comprehensive report in this exact format:\n"
                "=== JOB FIT SCORE ===\n"
                "Score: <percentage>%\n"
                "Verdict: <Strong Match / Moderate Match / Weak Match>\n\n"
                "=== SKILLS ALIGNMENT ===\n"
                "<bullet points of matching and missing skills>\n\n"
                "=== ROLE & COMPANY FIT ===\n"
                "<analysis of how the candidate fits the specific role and company>\n\n"
                "=== MARKET INSIGHTS FOR THIS ROLE ===\n"
                "Typical Salary Range for <role> at <experience level> in <location>: $XX,XXX - $XX,XXX\n"
                "Key skills employers look for: <list>\n"
                "Career growth trajectory: <description>\n\n"
                "=== COMPETITIVE LANDSCAPE ===\n"
                "<analysis of other companies hiring for similar roles and their compensation>\n\n"
                "=== ACTIONABLE RECOMMENDATIONS ===\n"
                "1. <specific recommendation based on research>\n"
                "2. <specific recommendation>\n"
                "3. <specific recommendation>\n"
                "4. <specific recommendation>\n"
                "5. <specific recommendation>\n"
            )

            from core.brain import Brain
            brain = Brain()
            report = loop.run_until_complete(
                brain.direct_query(prompt, max_tokens=1500, temperature=0.3)
            )
            self.after(0, lambda: self._show_report(report))
        except Exception as e:
            self.after(0, lambda: self.status_label.configure(text=f"Report generation failed: {e}"))
        finally:
            loop.close()
            self.after(0, lambda: self.report_btn.configure(state="normal", text="Generate Report"))

    def _show_report(self, report: str):
        tb4 = self._textboxes["recommend"]
        tb4.delete("0.0", "end")
        tb4.insert("0.0", report)
        self.tab_view.set("Recommendations")
        self.status_label.configure(text="Job Fit Report generated")
