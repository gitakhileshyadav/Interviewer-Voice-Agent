# Engineering Interview Coach

A multi-feature AI interview coach dashboard with voice-based mock interviews, resume analysis (multi-agent research pipeline), a coaching assistant that learns from past sessions, and intelligent job search. Speak naturally — the coach asks questions, listens to your answers, and provides detailed feedback.

## Features

| Feature | Description |
|---|---|
| **Interview Coach** | Voice-based mock interview with AI coach. WebRTC VAD, Groq cloud STT, Piper offline TTS, 30-minute timer, barge-in/interrupt, end-of-interview feedback |
| **Resume Analysis** | Multi-agent LangGraph research pipeline: resume analysis, company/GitHub research, skills gap analysis, hiring recommendation report. 4-tab UI with Generate Report |
| **Coaching Assistant** | Text chat with session-aware AI. Select past interview sessions in the dashboard — the coach references specific moments from those sessions to give personalized advice |
| **Job Search** | Search SimplyHired for jobs, fetch structured descriptions via JSON-LD, analyze match against your resume/JD via LLM |
| **Admin Panel** | Separate subprocess dashboard with log analysis, agent performance metrics, error summaries, daily LLM-generated reports |

## System Requirements

| Component | Minimum | Recommended |
|---|---|---|
| **CPU** | 2 cores, 2.0 GHz | 4 cores, 2.5 GHz |
| **RAM** | 8 GB | 16 GB |
| **Storage** | 2 GB free (models + venv) | 4 GB free |
| **OS** | Windows 10+ (Piper TTS is Windows-only) | Windows 11 |
| **Microphone** | Any built-in or USB mic | Headset with noise cancellation |
| **Speakers** | Built-in speakers | Headphones (to prevent echo) |
| **Network** | Broadband (Ollama + Groq API calls) | Broadband |
| **Python** | 3.10+ | 3.11+ |

**Software dependencies:**
- [Ollama](https://ollama.com/) installed and running (`ollama serve`)
- Ollama models pulled: `ollama pull gemma4:31b-cloud` and `ollama pull nomic-embed-text`
- [Groq API key](https://console.groq.com/) for cloud speech-to-text

## Setup from Scratch

```powershell
# 1. Clone
git clone https://github.com/gitakhileshyadav/Interviewer-Voice-Agent.git
cd Interviewer-Voice-Agent

# 2. Create virtual environment (recommended)
python -m venv coach_env
.\coach_env\Scripts\Activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Download Piper TTS binary and voice model
python download_piper.py

# 5. Copy and configure environment
copy .env.example .env
# Edit .env — add your Groq API key (GROQ_API_KEY=gsk_...)

# 6. Run
python run.py
```

**Verify Ollama is ready:**
```powershell
ollama list
# Should show: gemma4:31b-cloud  and  nomic-embed-text
```

## Architecture

```
run.py                         # Entry point — creates DashboardApp, installs admin logging
│
├── ui/dashboard.py            # Main CTk window (960×640)
│   ├── Sidebar: upload resume/JD, session checkboxes, status bar
│   ├── 4 feature cards in 2×2 grid
│   ├── Event queue → routes to child windows
│   └── Launches Toplevel windows for each feature
│
├── ui/interview_window.py     # Voice interview Toplevel (760×520)
│   ├── Chat bubbles with streaming text
│   ├── 30-minute timer, state indicator, Stop Session button
│   └── Thread-safe event queue from orchestrator
│
├── ui/analysis_window.py      # Resume analysis Toplevel (800×600)
│   ├── 4 tabs: Skills, Gaps, Research, Recommendations
│   └── Generate Report → LLM-powered Job Fit Report
│
├── ui/coach_window.py         # Coaching assistant Toplevel (700×500)
│   ├── Chat with session-aware AI
│   ├── Context indicator (resume + session count)
│   └── Refresh button to re-fetch session summaries
│
├── ui/job_search_window.py    # Job search Toplevel (900×700)
│   ├── Search SimplyHired by title/location/keywords
│   ├── Structured job cards with salary/rating/tags
│   └── Analyze Match → LLM resume-vs-job comparison
│
├── core/orchestrator.py       # Main controller — owns all engines
│   ├── DatabaseManager (async SQLite via aiosqlite)
│   ├── Brain (Ollama LLM client — streaming + direct_query)
│   ├── GroqSTTEngine (cloud STT via Groq Whisper API)
│   ├── TTSEngine (Piper offline TTS)
│   ├── FillerPlayer (300ms thinking sound)
│   └── EmbeddingManager (ChromaDB + Ollama nomic-embed-text)
│
├── core/session_state.py      # Singleton — shared state across all windows
│   ├── resume_text, job_description_text, merged_doc_text
│   ├── resume_analysis, research_briefing
│   ├── selected_session_ids (from dashboard checkboxes)
│   └── db, brain, embedder references (wired by orchestrator)
│
├── core/agents/               # Multi-agent LangGraph research pipeline
│   ├── graph.py               # Self-contained StateGraph engine
│   ├── models.py              # Pydantic data models
│   ├── supervisor_agent.py    # Routes analysis → research → done
│   ├── resume_analysis_agent.py  # Extract skills, gaps, profile
│   ├── research_agent.py      # Company/GitHub research
│   └── mcp_manager.py         # ToolManager: GitHub REST API + web fetching
│
├── admin/                     # Admin logging & dashboard
│   ├── log_database.py        # SQLite admin log DB (data/admin_logs.db)
│   ├── log_handler.py         # Python logging.Handler → admin DB
│   ├── log_agent.py           # LogAgent — LLM daily reports from logs
│   └── admin_panel.py         # Standalone CTk window (1200×800)
│
├── database_manager.py        # Async SQLite — sessions, messages, context window
├── download_piper.py          # Downloads Piper binary + voice model
├── .env / .env.example        # Groq API key, STT config
└── requirements.txt           # Python packages
```

### Data flow — Interview Coach

```
  ┌────────────────────────────────────────────────────────────┐
  │                USER SPEAKS (microphone)                     │
  └──────────┬─────────────────────────────────────────────────┘
             ▼
  ┌──────────────────────────────────────────┐
  │  GroqSTTEngine                           │
  │  • WebRTC VAD Mode 3 (aggressive)        │
  │  • Two-tier energy gate (200/300)        │
  │  • Silence detection → recording window  │
  │  • Barge-in during TTS playback          │
  │  • POST to api.groq.com/openai/v1/       │
  │    audio/transcriptions                  │
  │  • Sanity checks, 30s max utterance      │
  └──────────────────────┬───────────────────┘
                         ▼
  ┌──────────────────────────────────────────┐
  │  Orchestrator                            │
  │  • Saves user message to SQLite          │
  │  • Plays filler "thinking" sound         │
  │  • Queries ChromaDB for RAG context      │
  │  • Detects feedback keywords → full      │
  │    history + sets FEEDBACK state         │
  │  • Sends context to Brain for streaming  │
  └──────────────────────┬───────────────────┘
                         ▼
  ┌──────────────────────────────────────────┐
  │  Brain (Ollama gemma4:31b-cloud)         │
  │  • stream_response() — incremental       │
  │  • direct_query() — for agents/coach     │
  │  • HTTP 500 retry (2 attempts)           │
  │  • 150-token limit, temp 0.7             │
  └──────────────────────┬───────────────────┘
                         ▼
  ┌──────────────────────────────────────────┐
  │  Stream response → sentence buffer       │
  │  → TTS speak()                            │
  │  • Split on punctuation or 12-word        │
  │  • TTSEngine writes PCM to PyAudio       │
  │    via Piper subprocess                  │
  │  • asyncio.Lock serialises calls         │
  └──────────────────────┬───────────────────┘
                         ▼
  ┌──────────────────────────────────────────┐
  │  UI updates: streaming text, state,      │
  │  timer, status bar                       │
  └──────────────────────────────────────────┘
```

### Data flow — Multi-Agent Research Pipeline

```
  resume_text + job_description_text
              │
              ▼
  ┌─────────────────────┐
  │  StateGraph.arun()  │
  └──────────┬──────────┘
             │
  ┌──────────▼──────────┐
  │  SupervisorAgent    │←── routes based on progress
  │  (orchestrates)     │
  └──────────┬──────────┘
       ┌─────┴─────┐
       ▼           ▼
  ┌─────────┐ ┌─────────┐
  │Resume   │ │Research │
  │Analysis │ │Agent    │
  │Agent    │ │• GitHub │
  │• skills │ │  repos  │
  │• gaps   │ │• README │
  │• profile│ │• web    │
  └─────────┘ └─────────┘
       │           │
       └─────┬─────┘
             ▼
  ┌─────────────────────┐
  │  InterviewBriefing  │
  │  → research_briefing│
  │  → stored in        │
  │    SessionState     │
  └─────────────────────┘
```

### State machine — Interview

```
IDLE ──► DOCUMENTS_READY ──► INTERVIEW_ACTIVE ──► LISTENING
  ▲                                                    │
  │                                    ┌───────────────┼───────────────┐
  │                                    ▼               ▼               ▼
  │                               RECORDING       THINKING        SPEAKING
  │                                    │               │               │
  │                                    └───────────────┼───────────────┘
  │                                                    ▼
  │                                              LISTENING
  │                                                    │
  │                                                (loop)
  │                                                    │
  │                                           [user asks feedback]
  │                                                    │
  │                                              FEEDBACK ──► LISTENING
  └── (session end / time's up) ──────────────────────────
```

---

## Module Details

### `ui/dashboard.py` — Main Window

- Dark-theme main window (960×640, minsize 800×500)
- **Sidebar** (220px): Upload Resume / Upload JD buttons, scrollable session list with checkboxes, status bar (cloud/STT/TTS/embed), New Session / Admin buttons
- **Main area**: 4 feature cards in 2×2 grid (Interview Coach, Resume Analysis, Coaching Assistant, Job Search)
- Thread-safe event queue via `queue.Queue` polled every 50ms
- Session checkboxes update `session_state.selected_session_ids` live
- `_docs_loaded` / `_research_done` flags forward document state to InterviewWindow on open
- Admin button opens `admin_panel.py` as a separate subprocess

### `ui/interview_window.py` — Voice Interview

- Toplevel window (760×520, minsize 640×420)
- **Sidebar** (170px): Start Interview button (disabled until docs loaded), Research button, Stop Session button (red, enabled during interview), timer display, state indicator
- **Main area**: scrollable chat bubble area, text entry + Send button
- Auto-height chat bubbles (120px max, scrollbar after)
- Timer: 30-minute countdown, white → amber at 5 min → red at 2 min
- Stop Session: pauses mic, stops TTS, resets state to DOCUMENTS_READY/IDLE
- Window close → pauses mic (does not end session if active)
- `WM_DELETE_WINDOW` protocol calls `stt.pause()` + `destroy()`

### `ui/analysis_window.py` — Resume Analysis

- Toplevel window (800×600, minsize 600×400)
- Run Analysis button + Generate Report button
- 4-tab `CTkTabview`:
  - **Skills** — extracted key skills from resume
  - **Gaps** — gaps to probe between resume and role
  - **Research** — company research and GitHub repo analysis
  - **Recommendations** — structured InterviewBriefing output with candidate profile, experience highlights, focus areas, interview questions
- Generate Report → LLM-powered Job Fit Report (score, skills alignment, market insights, salary range, competitive landscape, recommendations)

### `ui/coach_window.py` — Coaching Assistant

- Toplevel window (700×500, minsize 500×400)
- Chat interface with text entry + Ask button + Refresh button
- Context indicator showing resume status and number of selected sessions
- Refresh button pre-fetches session summaries without asking a new question
- Builds LLM prompt from:
  - Resume/JD context (`merged_doc_text[:1500]`)
  - Research briefing
  - Session summaries (via `SessionState.summarize_sessions()`)
- Prompt tells LLM whether session history is available so it can reference specific moments or give general advice

### `ui/job_search_window.py` — Job Search

- Toplevel window (900×700, minsize 700×500)
- Search inputs: Job Title, Location, Keywords
- Structured job cards from SimplyHired `__NEXT_DATA__` parsing (title, company, location, salary, requirements, rating)
- Checkbox selection on each job card
- "Fetch Descriptions" → loads full descriptions via JSON-LD `JobPosting` schema
- "Analyze Match" → LLM resume-vs-job comparison with skill alignment score

### `core/orchestrator.py` — Controller

- Owns all engine instances; runs asyncio event loop on a daemon thread
- `state` property drives UI state indicator and STT behavior
- `start()` → launches background thread with `_run_async_loop()`
- `_run_async_loop()` → connects DB, starts STT, checks engines; wires up `SessionState` singleton
- `_begin_interview()` → creates session, activates mic via `stt.resume()`, starts 30-min timer, queries ChromaDB for first RAG context, streams first question
- `stop_interview()` → pauses mic, stops TTS, cancels stream, resets state
- `_process_llm_pipeline()` → saves message → plays filler → queries RAG → detects feedback → streams LLM response
- `_stream_llm_response()` → splits LLM output on sentence boundaries / 12-word threshold, calls TTS per segment, saves to SQLite
- `_timer_loop()` → counts down from 1800s, auto-pauses mic + requests feedback on expiry
- `on_silence_timeout()` → fires when STT detects 3s silence during LISTENING, feeds prompt nudge to LLM
- `trigger_interrupt()` → stops TTS, cancels stream, returns to LISTENING
- Mic lifecycle: `stt.resume()` called in `_begin_interview()`; `stt.pause()` called on timer expiry, feedback request, stop_interview()

### `core/groq_stt_engine.py` — Speech-to-Text

- **Model**: Groq Whisper API (`whisper-large-v3-turbo`) via POST to `https://api.groq.com/openai/v1/audio/transcriptions`
- **VAD**: WebRTC VAD Mode 3 (most aggressive), 30ms frame size
- **Energy gate**: Two-tier RMS threshold — 200 (idle/listening), 300 (during TTS playback, rejects echo)
- **Recording state machine**: 10-frame speaking streak (~300ms) → start recording; 30-frame silence streak (~900ms) → end recording → send to Groq API
- **Barge-in**: 12-frame speaking streak (~360ms) during SPEAKING → triggers interrupt
- **Post-SPEAKING grace**: 17 frames (~500ms) silence to let room echo decay
- **Silence timeout**: 100 frames (~3s) no speech during LISTENING → fires auto-prompt callback
- **Max utterance**: 30-second guard rail
- **Sanity checks**: whitelist for single-word answers, repetitive-pattern guard, filler-word rejection
- **Mic lifecycle**: `_open_mic()`/`_close_mic()`, `resume()`/`pause()` — mic only active during interview sessions
- **DEBUG mode**: `STT_DEBUG=1` env var for per-frame RMS/VAD/state logging

### `core/tts_engine.py` — Text-to-Speech

- **Backend**: Rhasspy Piper (`piper.exe` + `en_US-lessac-medium.onnx`), `--output_raw` mode, 22.05 kHz PCM
- **Serialisation**: `asyncio.Lock` ensures one speak call at a time (prevents concurrent subprocess access)
- **Pre-buffering**: reads ~1s of PCM before starting PyAudio playback to eliminate startup stutter
- **Buffer size**: 8192 frames (PyAudio), 16 KB reads from Piper stdout
- **Timeouts**: 5s first-read, 10s subsequent-read, 30s outer timeout on each speak call
- **Interrupt**: `stop()` kills the Piper process and closes the audio stream immediately
- **Error reporting**: optional `error_callback` surfaces failures as UI system messages

### `core/embedding_manager.py` — Document RAG

- **Vector store**: ChromaDB `PersistentClient` at `data/chroma/`, HNSW index with cosine similarity
- **Embedding model**: Ollama `nomic-embed-text` via HTTP API (no torch/sentence-transformers needed)
- **Chunking**: 150-word windows with 3-sentence overlap for context continuity
- **Session isolation**: each chunk tagged with `session_id` metadata for filtered queries
- **Flow**: `add_document()` → chunk → embed → upsert; `query()` → embed question → similarity search → top-3 chunks
- **Re-upload safety**: clears previous chunks for the session before storing new ones
- **Collection**: one shared collection (`document_contexts`)

### `core/session_state.py` — Shared State Singleton

- Singleton pattern: `SessionState()` always returns the same instance
- Fields:
  - `resume_text`, `job_description_text`, `merged_doc_text` — uploaded documents
  - `resume_analysis` — parsed `ResumeAnalysis` from multi-agent pipeline
  - `research_briefing` — raw findings string from research pipeline
  - `selected_session_ids` — list of session UUIDs checked in dashboard
  - `db`, `brain`, `embedder` — references wired by orchestrator after startup
- `summarize_sessions(session_ids)` → LLM generates 2-3 sentence summary per session
- `clear_documents()` — resets all document fields

### `core/brain.py` — Ollama LLM Interface

- Async streaming via `httpx.AsyncClient` POST to `http://localhost:11434/api/chat`
- Model: `gemma4:31b-cloud`
- `stream_response(history, context)` — streaming chat with RAG context as second system message
- `direct_query(prompt, max_tokens, temperature)` — non-streaming completion for agents/coach/jobs
- `check_connection()` — health check against Ollama API
- System prompt enforces interview coach persona (single question, no per-question feedback, comprehensive end feedback)
- HTTP 500 retry (2 attempts, 1s backoff)

### `core/agents/` — Multi-Agent Research Pipeline

Self-contained LangGraph-compatible pipeline with no external `langgraph` dependency:

- **`graph.py`** — `StateGraph` class with `add_node()`, `add_edge()`, `add_conditional_edges()`, `set_entry_point()`, `arun()`; supports conditional routing via `route()` function
- **`models.py`** — `ResumeAnalysis`, `InterviewBriefing` (pydantic-style dataclasses)
- **`supervisor_agent.py`** — Orchestrates the pipeline: runs resume analysis first, then parallel research, then compiles briefing; returns `(None, state)` to let conditional router decide next step
- **`resume_analysis_agent.py`** — Extracts candidate profile, key skills, experience highlights, gaps, focus areas, suggested interview questions from resume+JD text. JSON parsing with `_clean_json()` (brace-depth fallback), `_extract_json_braces()` (greedy regex), and debug logging of raw output
- **`research_agent.py`** — Company research (web fetch for company info) and GitHub research (repo metadata, README, commit activity)
- **`mcp_manager.py`** — `ToolManager` with httpx-based tools: `github_get_repo()`, `github_get_readme()`, `github_list_commits()`, `github_search_repositories()`, `web_fetch_text()`, `web_fetch_structured()`; also `search_jobs()` (SimplyHired `__NEXT_DATA__` JSON parsing) and `get_job_details()` (JSON-LD `JobPosting` schema)

### `core/filler.py` — Thinking Sound

- Plays a 300ms soft "breath/thinking" white-noise clip during LLM latency
- Auto-generates `data/filler.wav` on first run (sinusoidal envelope, 15% noise + 5% 100 Hz hum)
- Uses dedicated PyAudio output stream

### `database_manager.py` — Async SQLite

- **Library**: `aiosqlite` (wraps sqlite3 in a background thread)
- **Schema**: `sessions` (UUID PK, title, created_at) + `messages` (id PK, session_id FK, role, content, timestamp)
- **Performance**: WAL journal, NORMAL sync, 8 MB cache, TEMP_STORE=MEMORY
- **Context window**: `get_context_window()` returns last N exchange pairs (default 3)
- **Upsert safety**: PRAGMAs batched in `executescript()` to avoid "cannot change inside a transaction" errors

### `admin/` — Admin Logging & Dashboard

- **`log_database.py`** — `AdminLogDB`: SQLite with WAL mode, `check_same_thread=False` for cross-thread access. Schema: `admin_logs` table (timestamp, level, logger_name, message, module, function, line, session_id). Methods: `insert_log()`, `get_recent_logs()`, `get_error_summary()`, `get_agent_stats()`
- **`log_handler.py`** — `AdminLogHandler`: Python `logging.Handler` that writes all log records to admin DB with thread-safe lock
- **`log_agent.py`** — `LogAgent`: Own `Brain()` instance, `generate_daily_report()` queries recent logs + errors + stats, generates LLM summary report
- **`admin_panel.py`** — Standalone CTk window (1200×800, minsize 900×600), 4 tabs: Dashboard (summary stats), Agent Logs (filterable table), Performance (response times, agent counts), User Activity (session timeline). Auto-refresh every 15s, "Run Log Analysis" button calls `LogAgent.generate_daily_report()`

### `download_piper.py` — Setup Script

- Downloads Piper Windows binary from GitHub releases (`piper.exe` + DLLs)
- Downloads `en_US-lessac-medium.onnx` voice model + JSON config from HuggingFace
- Extracts to `data/piper/`; skips if files already exist

---

## Configuration

`.env` file:

| Variable | Default | Description |
|---|---|---|
| `GROQ_API_KEY` | — | Groq API key for cloud STT (get from console.groq.com) |
| `Groq_Voice_api` | — | Legacy fallback env var name for Groq API key |
| `GROQ_STT_MODEL` | `whisper-large-v3-turbo` | Groq STT model: `whisper-large-v3-turbo` (fast) or `whisper-large-v3` (accurate) |
| `MAX_UTTERANCE_SECONDS` | `30` | Max audio recording duration per utterance |
| `STT_DEBUG` | `0` | Per-frame STT logging (`1` = enabled) |

---

## Key Design Decisions

| Decision | Rationale |
|---|---|
| Multi-window MDI (Toplevel) vs single-window | Each feature is independent; user can open multiple at once; dashboard remains root |
| SessionState singleton | One upload = all features see it; no need to pass state through constructors |
| Groq API for STT (not faster-whisper) | Saves ~500 MB RAM + CPU; no local model loading; faster cold start |
| Piper for TTS | Fully offline, fast (<100ms first-word latency), high-quality US English voice |
| Self-contained StateGraph (no langgraph pip) | No internet access to install packages; lightweight enough for this pipeline |
| SimplyHired scraping (not Indeed/LinkedIn) | Server-rendered `__NEXT_DATA__` JSON is parseable; no API key needed |
| Admin as subprocess with separate DB | Isolates admin crashes from main app; independent Brain instance |
| Mic off by default | No accidental audio capture on app start; `resume()` only during interview |
| Ollama for embeddings (not torch) | Reuses already-pulled model; no sentence-transformers dependency |
| `asyncio.Lock` on TTS | Prevents concurrent Piper pipe writes on rapid interrupts |
| Two-tier RMS energy gate | Threshold=200 (listening) / 300 (during TTS) rejects speaker echo |
| WebRTC VAD Mode 3 | Most aggressive setting for noisy laptop microphones |
| `executescript()` for PRAGMAs | Avoids "cannot change inside a transaction" in aiosqlite |
| `verify=False` on httpx client | Allows self-signed SSL certificates in corporate networks |

---

## Troubleshooting

**"Ollama not reachable"**
→ Ensure Ollama is running (`ollama serve`), and models are pulled: `ollama pull nomic-embed-text` and `ollama pull gemma4:31b-cloud`

**"Groq API error"**
→ Check your `GROQ_API_KEY` in `.env`. Verify the key is valid at console.groq.com. If using the legacy `Groq_Voice_api` var, rename it to `GROQ_API_KEY`

**"No module named 'faster_whisper'"**
→ Run `pip install -r requirements.txt`. Note: faster-whisper is still in requirements.txt but is no longer used at runtime (Groq API replaces it)

**"Piper binary not found"**
→ Run `python download_piper.py`

**STT not detecting speech**
→ Check the mic is selected as default input device. Increase `RMS_THRESHOLD` in `groq_stt_engine.py` or lower it if the mic is quiet. Enable `STT_DEBUG=1` for per-frame diagnostics

**Groq STT returning empty transcriptions**
→ Check network connectivity to `api.groq.com`. Ensure the audio is not too quiet (RMS below threshold). Try increasing `RMS_THRESHOLD_ACTIVE` to start recording on quieter speech

**Audio feedback loop (mic hears speaker)**
→ Lower speaker volume or use headphones. The energy gate (threshold 300 during TTS) rejects echo above ~60 dB ambient

**Admin panel not showing logs**
→ Ensure `admin/log_handler.py` installed successfully at startup (check `data/coach.log`). The admin DB is at `data/admin_logs.db`
