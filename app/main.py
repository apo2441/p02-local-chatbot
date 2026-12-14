"""LocalChat — a simple chatbot that runs an open-source LLM on your own computer through Ollama.

Run with:  uvicorn app.main:app --port 8000   then open http://localhost:8000
"""
import asyncio
import json
import os
import signal
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from . import config
from .ollama_client import OllamaClient, OllamaError
from .rag import (
    DocumentStore,
    build_context,
    chunk_pages,
    doc_prefix,
    extract_pages,
    query_prefix,
)

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

store = DocumentStore()


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.ollama = OllamaClient(config.OLLAMA_URL)
    yield
    await app.state.ollama.close()


app = FastAPI(title="LocalChat", lifespan=lifespan)


def ollama() -> OllamaClient:
    return app.state.ollama


def same_model(a: str, b: str) -> bool:
    """'llama3.2' and 'llama3.2:latest' are the same model in Ollama."""
    norm = lambda n: n if ":" in n else f"{n}:latest"
    return norm(a) == norm(b)


# ---------------------------------------------------------------- status


@app.get("/api/health")
async def health():
    try:
        version = await ollama().version()
        models = await ollama().list_models()
    except OllamaError as exc:
        return {"ollama": False, "error": str(exc), "url": config.OLLAMA_URL}

    chat_models = [m for m in models if not m["is_embedding"]]
    default = next(
        (m["name"] for m in chat_models if same_model(m["name"], config.DEFAULT_CHAT_MODEL)),
        chat_models[0]["name"] if chat_models else None,
    )
    return {
        "ollama": True,
        "version": version,
        "url": config.OLLAMA_URL,
        "models": chat_models,
        "default_model": default,
        "embed_model": config.EMBED_MODEL,
        "embed_model_available": any(same_model(m["name"], config.EMBED_MODEL) for m in models),
        "embed_model_size": config.EMBED_MODEL_SIZE,
        "suggested_models": [
            {"name": n, "label": label, "size": size}
            for n, label, size in config.SUGGESTED_MODELS
            if not any(same_model(m["name"], n) for m in models)
        ],
        "documents": store.summaries(),
    }


# ---------------------------------------------------------------- chat


class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    model: str
    messages: list[Message] = Field(min_length=1)
    temperature: float = Field(0.7, ge=0.0, le=2.0)
    use_documents: bool = True


def event(**data) -> str:
    """One line of newline-delimited JSON sent to the browser."""
    return json.dumps(data, ensure_ascii=False) + "\n"


@app.post("/api/chat")
async def chat(req: ChatRequest):
    async def generate():
        started = time.perf_counter()
        question = req.messages[-1].content
        system = config.SYSTEM_PROMPT
        retrieval_ms = None

        try:
            # 1) Retrieval: find the PDF passages that match the question.
            if req.use_documents and len(store):
                t = time.perf_counter()
                [qvec] = await ollama().embed(config.EMBED_MODEL, [query_prefix(config.EMBED_MODEL) + question])
                hits = store.search(qvec, config.TOP_K, config.MIN_SIMILARITY)
                retrieval_ms = round((time.perf_counter() - t) * 1000)
                yield event(type="sources", sources=hits, retrieval_ms=retrieval_ms)
                if hits:
                    system += "\n\n" + config.RAG_INSTRUCTIONS + "\n\n" + build_context(hits)

            # 2) Generation: stream the answer from the local model.
            history = [m.model_dump() for m in req.messages[-config.HISTORY_LIMIT :]]
            messages = [{"role": "system", "content": system}] + history
            first_token_at = None
            async for chunk in ollama().chat_stream(req.model, messages, req.temperature):
                piece = chunk.get("message", {}).get("content", "")
                if piece:
                    if first_token_at is None:
                        first_token_at = time.perf_counter()
                    yield event(type="token", content=piece)
                if chunk.get("done"):
                    eval_count = chunk.get("eval_count", 0)
                    eval_ns = chunk.get("eval_duration", 0)
                    yield event(
                        type="done",
                        stats={
                            "model": req.model,
                            "output_tokens": eval_count,
                            "prompt_tokens": chunk.get("prompt_eval_count", 0),
                            "tokens_per_sec": round(eval_count / (eval_ns / 1e9), 1) if eval_ns else None,
                            "time_to_first_token_ms": round((first_token_at - started) * 1000)
                            if first_token_at
                            else None,
                            "total_ms": round((time.perf_counter() - started) * 1000),
                            "model_load_ms": round(chunk.get("load_duration", 0) / 1e6),
                            "retrieval_ms": retrieval_ms,
                        },
                    )
        except OllamaError as exc:
            yield event(type="error", message=str(exc))

    return StreamingResponse(generate(), media_type="application/x-ndjson")


# ---------------------------------------------------------------- documents


@app.get("/api/documents")
async def list_documents():
    return store.summaries()


@app.post("/api/documents")
async def upload_document(file: UploadFile = File(...)):
    name = file.filename or "document.pdf"
    if not name.lower().endswith(".pdf"):
        raise HTTPException(400, "Only PDF files are supported.")
    data = await file.read()
    if len(data) > config.MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"The file is larger than {config.MAX_UPLOAD_MB} MB.")

    started = time.perf_counter()
    try:
        pages, total_pages = await run_in_threadpool(extract_pages, data)
    except Exception as exc:  # pypdf raises many different errors for broken files
        raise HTTPException(400, f"Couldn't read this PDF: {exc}") from exc
    if not pages:
        raise HTTPException(
            422, "This PDF has no selectable text (it may be a scanned image), so it can't be searched."
        )

    chunks = chunk_pages(pages, config.CHUNK_SIZE, config.CHUNK_OVERLAP)
    try:
        prefix = doc_prefix(config.EMBED_MODEL)
        vectors = await ollama().embed(config.EMBED_MODEL, [prefix + c.text for c in chunks])
    except OllamaError as exc:
        raise HTTPException(502, str(exc)) from exc

    doc = store.add(name, total_pages, chunks, vectors)
    return {**doc.summary(), "processing_ms": round((time.perf_counter() - started) * 1000)}


@app.delete("/api/documents/{doc_id}")
async def delete_document(doc_id: str):
    if not store.remove(doc_id):
        raise HTTPException(404, "Document not found.")
    return {"ok": True}


# ---------------------------------------------------------------- models & app control


class PullRequest(BaseModel):
    model: str = Field(min_length=1, max_length=100)


@app.post("/api/pull")
async def pull_model(req: PullRequest):
    """Download a model through Ollama, streaming the progress to the page (no terminal needed)."""

    async def generate():
        try:
            async for p in ollama().pull_stream(req.model):
                total, done = p.get("total"), p.get("completed")
                percent = round(done / total * 100, 1) if total and done else None
                yield event(type="progress", status=p.get("status", ""), percent=percent)
            yield event(type="done")
        except OllamaError as exc:
            yield event(type="error", message=str(exc))

    return StreamingResponse(generate(), media_type="application/x-ndjson")


@app.post("/api/shutdown")
async def shutdown():
    """Stop the LocalChat server (used by the Quit button). Ollama itself keeps running."""
    loop = asyncio.get_running_loop()
    loop.call_later(0.5, os.kill, os.getpid(), signal.SIGTERM)
    return {"ok": True}


# The web page. Mounted last so the /api routes above take priority.
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
