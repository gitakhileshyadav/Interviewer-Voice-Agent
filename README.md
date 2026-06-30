# Engineering Interview Coach

A voice-based AI interview coach that conducts realistic engineering practice interviews. Speak naturally — the coach asks questions, listens to your answers, and provides detailed feedback at the end.

## System Requirements

| Component | Minimum | Recommended |
|---|---|---|
| **CPU** | 2 cores, 2.0 GHz | 4 cores, 2.5 GHz |
| **RAM** | 8 GB | 16 GB |
| **Storage** | 2 GB free (models + venv) | 4 GB free |
| **OS** | Windows 10+ (Piper TTS is Windows-only) | Windows 11 |
| **Microphone** | Any built-in or USB mic | Headset with noise cancellation |
| **Speakers** | Built-in speakers | Headphones (to prevent echo) |
| **Network** | Broadband (Ollama API calls) | Broadband |
| **Python** | 3.10+ | 3.11+ |

**Software dependencies:**
- [Ollama](https://ollama.com/) installed and running (`ollama serve`)
- Ollama models pulled: `ollama pull gemma4:31b-cloud` and `ollama pull nomic-embed-text`

## Setup from Scratch

Clone the repository and set up the environment:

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

# 5. (Optional) Copy and edit environment config
copy .env.example .env

# 6. Run
python run.py
```

**Verify Ollama is ready:**
```powershell
ollama list
# Should show: gemma4:31b-cloud  and  nomic-embed-text
```

---

## Architecture

```
run.py                      # Entry point — creates UI, sets up logging
├── ui/ui.py                # CustomTkinter GUI window
│   └── core/orchestrator.py # Main controller, owns all engines
│       ├── database_manager.py   # Async SQLite (aiosqlite)
│       ├── core/brain.py         # Ollama LLM client (streaming)
│       ├── core/stt_engine.py    # Speech-to-Text (faster-whisper + WebRTC VAD)
│       ├── core/tts_engine.py    # Text-to-Speech (Piper offline)
│       ├── core/filler.py        # 300ms "thinking" sound player
│       └── core/embedding_manager.py  # ChromaDB + Ollama embeddings (RAG)
```

### Data flow

```
  ┌──────────────────────────────────────────────────────────────┐
  │                USER SPEAKS (microphone)                      │
  └──────────┬───────────────────────────────────────────────────┘
             ▼
  ┌──────────────────────┐    ┌──────────────────────────────┐
  │  STTEngine           │    │  Pre-processing:             │
  │  • WebRTC VAD (Mode3)│───►│  • RMS normalisation         │
  │  • Energy gate       │    │  • Butterworth bandpass      │
  │  • Silence detection │    │    (300–3400 Hz)             │
  │  • Barge-in          │    │  • Spectral-gate noise       │
  │  • faster-whisper    │    │    suppression (noisereduce) │
  └──────────────────────┘    └──────────────────────────────┘
             ▼
  ┌────────────────────────────────────────────────────────────┐
  │  Orchestrator                                              │
  │  • Saves user message to SQLite                            │
  │  • Plays filler "thinking" sound                           │
  │  • Queries ChromaDB for RAG context                        │
  │  • Detects feedback keywords (→ full history)              │
  │  • Sends context to Brain for LLM streaming                │
  └────────────────────────────────────────────────────────────┘
             ▼
  ┌──────────────────────┐    ┌──────────────────────────────┐
  │  Brain (Ollama)      │    │  System prompt:              │
  │  • stream_response() │───►│  Interview coach persona     │
  │  • HTTP 500 retry    │    │  • One question at a time    │
  │  • 30s timeout       │    │  • No per-question feedback  │
  │  • 150 token limit   │    │  • End-of-session assessment │
  └──────────────────────┘    └──────────────────────────────┘
             ▼
  ┌────────────────────────────────────────────────────────────┐
  │  Stream response → sentence buffer → TTS speak()           │
  │  • Split on punctuation or 12-word threshold               │
  │  • TTSEngine writes PCM to PyAudio via Piper subprocess    │
  └────────────────────────────────────────────────────────────┘
             ▼
  ┌────────────────────────────────────────────────────────────┐
  │  UI updates: streaming text bubble, state indicator,       │
  │  timer, status bar                                         │
  └────────────────────────────────────────────────────────────┘
```

### State machine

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

## Module details

### `ui/ui.py` — CustomTkinter Window

- Dark-theme window (760×520, minsize 640×420)
- **Sidebar** (170px): session management, Start Interview button, Upload Doc, session history buttons, compact status bar (cloud/STT/TTS/embed status)
- **Main pane**: top bar with session title, timer, state indicator, voice instruction label; scrollable chat area; bottom row with text entry, Send, and Stop buttons
- Thread-safe UI updates via `queue.Queue` polled every 50ms
- Timer color: white → amber at 5 min → red at 2 min

### `core/orchestrator.py` — Controller

- Owns all engine instances; runs asyncio event loop on a daemon thread
- `state` property drives UI state indicator and STT behavior
- `_begin_interview()`: starts 30-min timer, queries ChromaDB for first RAG context, streams first question
- `_process_llm_pipeline()`: saves user message → plays filler → queries RAG → detects feedback → streams LLM response
- `_stream_llm_response()`: splits LLM output on sentences/word-count, calls TTS per segment, saves to SQLite
- `_timer_loop()`: counts down from 1800s, auto-requests feedback on expiry
- `on_silence_timeout()`: fires when STT detects 3s silence during LISTENING — feeds a prompt nudge to the LLM

### `core/brain.py` — Ollama LLM Interface

- Async streaming via `httpx.AsyncClient` POST to `http://localhost:11434/api/chat`
- Model: `gemma4:31b-cloud` (150 token limit, temperature 0.7)
- System prompt enforces interview coach persona (single question, no per-question feedback, comprehensive end feedback)
- Injects RAG context as a second system message
- HTTP 500 retry (2 attempts, 1s backoff)
- CPU affinity set to Core 1 (spares Core 0 for UI rendering on dual-core machines)

### `core/stt_engine.py` — Speech-to-Text

- **Model**: faster-whisper `base.en` (OOM fallback to `tiny.en`), `int8` compute, `cpu` device
- **VAD**: WebRTC VAD Mode 3 (most aggressive), 30ms frame size, energy gate RMS threshold 200 (300 during TTS playback)
- **Audio pre-processing**: RMS normalisation (target 0.1), Butterworth 2nd-order bandpass (300–3400 Hz), spectral-gating noise suppression (noisereduce)
- **Recording state machine**:
  - `speaking_streak ≥ 10` frames (~300ms) → start recording
  - `silence_streak ≥ 30` frames (~900ms) → end recording → transcribe
- **Barge-in**: `speaking_streak ≥ 12` frames (~360ms) during SPEAKING → triggers interrupt
- **Post-SPEAKING grace**: 17 frames (~500ms) silence to let room echo decay
- **Silence timeout**: 100 frames (~3s) without speech during LISTENING → fires auto-prompt callback
- **Sanity checks**: whitelist for single-word answers (`ok`, `yes`, `no`, etc.), repetitive-pattern guard, filler-word rejection
- **DEBUG mode**: `STT_DEBUG=1` for per-frame RMS/VAD/state logging
- Async safe: model loaded via `run_in_executor`, HF Hub offline mode handled via env var + module constant

### `core/tts_engine.py` — Text-to-Speech

- **Backend**: Rhasspy Piper (`piper.exe` + `en_US-lessac-medium.onnx`), `--output_raw` mode, 22.05 kHz PCM
- **Serialisation**: `asyncio.Lock` ensures one speak call at a time (prevents concurrent subprocess access)
- **Pre-buffering**: reads ~1s of PCM before starting PyAudio playback to eliminate startup stutter
- **Buffer size**: 8192 frames (PyAudio), 16 KB reads from Piper stdout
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

### `core/filler.py` — Thinking Sound

- Plays a 300ms soft "breath/thinking" white-noise clip during LLM latency
- Auto-generates `data/filler.wav` on first run (sinusoidal envelope, 15% noise + 5% 100 Hz hum)
- Uses dedicated PyAudio output stream (non-blocking for caller, but short enough to be unnoticeable)

### `database_manager.py` — Async SQLite

- **Library**: `aiosqlite` (wraps sqlite3 in a background thread)
- **Schema**: `sessions` (UUID PK, title, created_at) + `messages` (id PK, session_id FK, role, content, timestamp)
- **Performance**: WAL journal, NORMAL sync, 8 MB cache, TEMP_STORE=MEMORY
- **Context window**: `get_context_window()` returns last N exchange pairs (default 3) — keeps LLM token count low
- **Upsert safety**: PRAGMAs batched in `executescript()` to avoid "cannot change inside a transaction" errors

### `run.py` — Entry Point

- Configures logging (stdout + `data/coach.log`)
- Silences noisy third-party loggers (chromadb, httpx, httpcore)
- Creates `InterviewCoachUI` and enters `mainloop()`

### `download_piper.py` — Setup Script

- Downloads Piper Windows binary from GitHub releases
- Downloads `en_US-lessac-medium.onnx` voice model + JSON config from HuggingFace
- Extracts to `data/piper/`; skips if files already exist

---

## Configuration

`.env` file:

| Variable | Default | Description |
|---|---|---|
| `WHISPER_MODEL` | `base.en` | Whisper model size (OOM fallback to `tiny.en`) |
| `STT_DEBUG` | `0` | Per-frame STT logging (`1` = enabled) |
| `MAX_UTTERANCE_SECONDS` | `30` | Max audio recording duration per utterance |

---

## Key Design Decisions

| Decision | Rationale |
|---|---|
| Ollama for embeddings (not torch) | Saves ~500 MB venv; reuses already-pulled model |
| `asyncio.Lock` on TTS | Prevents concurrent Piper pipe writes on rapid interrupts |
| Two-tier RMS energy gate | Threshold=200 (listening) / 300 (during TTS) rejects speaker echo |
| VAD Mode 3 | Most aggressive VAD setting for noisy laptop microphones |
| `sosfilt` over `lfilter` | Numerically stable for second-order section filters |
| `executescript()` for PRAGMAs | Avoids "cannot change inside a transaction" in aiosqlite |
| Offline-first model loading | Faster startup when model is cached; retries online on miss |
| Spectral gating via noisereduce | No Windows wheel available for WebRTC noise gain |
| `HF_HUB_OFFLINE` module constant | huggingface_hub uses a module-level constant, not just env var |

---

## Troubleshooting

**"Ollama not reachable"**
→ Ensure Ollama is running (`ollama serve`), and models are pulled: `ollama pull nomic-embed-text` and `ollama pull gemma4:31b-cloud`

**"No module named 'faster_whisper'"**
→ Run `pip install -r requirements.txt`

**"Piper binary not found"**
→ Run `python download_piper.py`

**STT not detecting speech**
→ Increase `energy_threshold` in `stt_engine.py` (line 199) or lower it if the mic is quiet. Check with `STT_DEBUG=1`

**Transcription latency high**
→ The `_preprocess_audio()` pipeline (especially noisereduce spectral gating) adds CPU overhead. Set `WHISPER_MODEL=tiny.en` for faster inference

**Audio feedback loop (mic hears speaker)**
→ Lower speaker volume or use headphones. The energy gate (threshold 300 during TTS) rejects echo above ~60 dB ambient
