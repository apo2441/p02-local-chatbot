# LocalChat: a simple chatbot with open-source LLMs that runs on your own computer

**SENG 481 Introduction to Generative AI, Final Project P02**
*Create Simple Chatbot with Open Source LLMs (LLM will be on your computer)*

Team: Mehmet Emir Yurt · Öykü Gökmen · Abdullah Ghassan Hussain Alamarah · Selin Yaycı · Zeynep Ersal

---

LocalChat is a web chatbot whose language model runs **entirely on the local machine**. It uses no cloud API, needs no API key, and works with Wi-Fi turned off. The model is served by [Ollama](https://ollama.com), and LocalChat adds a Python backend and a chat interface on top.

![LocalChat answering a question from an uploaded PDF, with cited pages and live speed stats](docs/screenshots/pdf-answer.jpg)

**Measured on an Apple M4 MacBook Pro** with Llama 3.2 3B: 40–45 tokens per second, about 0.1 s to the first word once the model is loaded, and correct, page-cited answers about an uploaded PDF. Full results are in the [project report](docs/SENG481_P02_Report.pdf).

## Features

- **Chat with a local open-source LLM** (Llama 3.2, Qwen 2.5, Gemma, Mistral, or any model pulled with Ollama). Answers stream word by word, and the bot remembers earlier messages in the conversation.
- **Model switcher and temperature control** to compare models and creativity levels live.
- **Live performance stats** for every answer: tokens per second, time to first token, total time, and prompt/output token counts. These show the model really is running on this hardware.
- **Chat with a PDF (RAG).** Upload a PDF and the bot answers from it, cites the passages it used as [1], [2], and shows the source page and similarity score.
- **One-click model downloads** with a progress bar, and **double-click launchers** for macOS and Windows, so no terminal is needed.
- **Stop button**, **new chat**, Markdown and code rendering, and clear error messages (for example when Ollama isn't running or a model isn't installed).

## How it works

![Architecture: browser, FastAPI backend and Ollama all run on the same computer](docs/screenshots/architecture.png)

```
 Browser (static/)            FastAPI backend (app/)                  Ollama (localhost:11434)
 ─────────────────            ──────────────────────                  ────────────────────────
 chat UI, stats,   ──HTTP──▶  /api/chat   ── builds prompt ───────▶  chat model (e.g. llama3.2:3b)
 PDF upload        ◀─stream─  (NDJSON)    ◀─ streamed tokens ─────
                              /api/documents ─ PDF → text → chunks ▶  embedding model (nomic-embed-text)
                              in-memory vector store (NumPy)
```

**Chat:** the browser sends the conversation to `/api/chat`. The backend adds a system prompt and forwards it to Ollama's `/api/chat` with streaming on. Each token is passed straight back to the browser as one line of JSON. When the answer finishes, Ollama reports token counts and timings, which become the stats.

**PDF question answering (Retrieval-Augmented Generation):**
1. `pypdf` extracts the text of each page.
2. The text is split into overlapping chunks of about 900 characters (150 characters overlap), so each chunk can be cited with one page number.
3. Each chunk is turned into a vector by the local embedding model `nomic-embed-text`.
4. For every question, the question is embedded too, and the most similar chunks are found by cosine similarity (top 4, minimum 0.30).
5. Those chunks are put into the system prompt with numbers, and the model is told to answer from them and cite them.

Everything (model, embeddings, vectors, documents) stays on the computer.

## Quick start (no terminal needed)

You need two free programs installed once: **[Ollama](https://ollama.com/download)** and **Python 3.9+** (already on most Macs with developer tools; otherwise get it from [python.org](https://www.python.org/downloads/)).

**macOS:** put the `p02-local-chatbot` folder in your **home folder** (Finder › Go › Home), not in Downloads, Desktop or Documents, because macOS blocks apps from working inside those. Then double-click **`LocalChat.app`** in it.
- It starts Ollama, starts the LocalChat server in the background and opens the chat in your browser.
- The first start sets up a Python environment (about a minute, a notification tells you). Later starts take about a second.
- To launch it from the Dock, **drag** `LocalChat.app` to the Dock. Don't move the app out of the project folder.
- **First time only:** macOS may block the app because it isn't from the App Store. Go to **System Settings › Privacy & Security**, scroll down and click **Open Anyway** (on older macOS: right-click the app › Open).

**Windows:** double-click **`LocalChat.bat`**. It does the same, and the server runs in a minimized window.

**Models:** if no model is installed yet, the page shows a **Download** button (Llama 3.2 3B, about 2 GB) with a progress bar. PDF questions need the small embedding model, which has its own download button. More models (Qwen 2.5 7B, Gemma 3 4B) are under *Add another model*.

**To stop:** click **Quit LocalChat** at the bottom of the sidebar. Ollama keeps running in the menu bar (quit it there if you want).

If something goes wrong on macOS, the log is in `~/Library/Logs/LocalChat.log`.

### Terminal alternative

```bash
ollama pull llama3.2:3b && ollama pull nomic-embed-text   # or use the download buttons in the page
./run.sh                                                  # macOS / Linux
```
Manual start on any OS:
```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --port 8000
```

## Configuration

All settings are in `app/config.py` and can be overridden with environment variables:

| Variable | Default | Meaning |
|---|---|---|
| `OLLAMA_URL` | `http://localhost:11434` | Where Ollama runs |
| `CHAT_MODEL` | `llama3.2:3b` | Model selected when the page opens |
| `EMBED_MODEL` | `nomic-embed-text` | Embedding model for PDFs |
| `CHUNK_SIZE` / `CHUNK_OVERLAP` | `900` / `150` | PDF chunking, in characters |
| `TOP_K` / `MIN_SIMILARITY` | `4` / `0.30` | How many passages are used per question |
| `HISTORY_LIMIT` | `20` | Earlier messages sent as conversation memory |

Example: `CHAT_MODEL=qwen2.5:7b ./run.sh`

## Project structure

```
p02-local-chatbot/
├── app/
│   ├── main.py            FastAPI app: chat streaming, stats, document endpoints
│   ├── ollama_client.py   Async client for the Ollama REST API
│   ├── rag.py             PDF extraction, chunking, vector store, similarity search
│   └── config.py          Settings and system prompts
├── static/                Web interface (HTML, CSS, JavaScript, no external libraries)
├── LocalChat.app/         Double-click launcher for macOS
├── LocalChat.bat          Double-click launcher for Windows
├── dev/mock_ollama.py     Fake Ollama server for testing without a model
├── requirements.txt
└── run.sh
```

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Ollama status, installed models, loaded documents |
| POST | `/api/chat` | Streams `sources`, `token`, `done` (with stats) and `error` events as NDJSON |
| POST | `/api/pull` | Downloads a model through Ollama, streaming progress |
| POST | `/api/shutdown` | Stops the LocalChat server (the Quit button) |
| POST | `/api/documents` | Upload a PDF (multipart `file`) |
| GET | `/api/documents` | List uploaded PDFs |
| DELETE | `/api/documents/{id}` | Remove a PDF |

## Suggested live demo (about 8 minutes)

1. Double-click LocalChat.app. Point out the installed models in the dropdown.
2. **Turn Wi-Fi off** to prove there's no cloud.
3. Ask a general question, then a coding question, and point at the tokens/second stat.
4. Ask a follow-up ("make it shorter") to show the conversation memory.
5. Switch to a second model and ask the same question. Compare answer quality and speed.
6. Upload a PDF (the repo includes `docs/demo/SENG481_submission_instructions.pdf` for this) and ask about details only it contains. Open the sources to show page numbers and similarity scores.
7. Ask something the PDF doesn't cover, and show the bot says so.
8. Turn the temperature up and down to show its effect.

## Testing without Ollama

`dev/mock_ollama.py` imitates Ollama's API with canned answers, so the whole app can be tested on a machine without a model:

```bash
uvicorn dev.mock_ollama:app --port 11434   # in one terminal
uvicorn app.main:app --port 8000           # in another
```

## Troubleshooting

- **"Ollama is not running"**: open the Ollama app, or run `ollama serve`.
- **"The model … isn't installed"**: run the `ollama pull …` command shown in the message.
- **PDF upload says the embedding model is missing**: run `ollama pull nomic-embed-text`.
- **"This PDF has no selectable text"**: the PDF is a scanned image. Use a PDF with real text.
- **The first answer is slow**: the model is being loaded into memory. Later answers are much faster.

Uploaded documents are kept in memory and cleared when the server restarts.

## Project documents

- [Final project report (PDF)](docs/SENG481_P02_Report.pdf)
- [Presentation slides (PowerPoint)](docs/SENG481_P02_Presentation.pptx)

## Team

| Member | Main responsibilities |
|---|---|
| Abdullah Ghassan Hussain Alamarah | Project lead, system architecture, FastAPI backend, Ollama integration, PDF question answering (RAG), launchers, GitHub repository, live demo |
| Mehmet Emir Yurt | Chat interface: streaming display, Markdown rendering, sidebar, model and temperature controls, statistics panel |
| Öykü Gökmen | Model research and selection, performance and RAG testing, mock Ollama test server, results analysis |
| Zeynep Ersal | Documentation: README, setup guide, report editing and references |
| Selin Yaycı | Presentation slides, screenshots, demo script, Windows launcher testing |

