"""A fake Ollama server for testing the app on a machine without Ollama or a GPU.

It answers the same API calls as Ollama (version, tags, chat streaming, embed) with canned text,
so the UI, streaming, stats and PDF retrieval can be checked end to end.

    uvicorn dev.mock_ollama:app --port 11434
"""
import asyncio
import hashlib
import json
import re
import time

import os

import numpy as np
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

app = FastAPI()
# Start with no models installed:  MOCK_MODELS= uvicorn dev.mock_ollama:app --port 11434
MODELS = [m for m in os.getenv("MOCK_MODELS", "llama3.2:3b,qwen2.5:7b,nomic-embed-text:latest").split(",") if m]


@app.post("/api/pull")
async def pull(req: Request):
    body = await req.json()
    name = body.get("model") or body.get("name")
    if ":" not in name:
        name += ":latest"

    async def stream():
        yield json.dumps({"status": "pulling manifest"}) + "\n"
        total = 2_000_000_000
        for i in range(1, 21):
            await asyncio.sleep(0.1)
            yield json.dumps({"status": "pulling 6a0746a1ec1a", "total": total, "completed": total * i // 20}) + "\n"
        yield json.dumps({"status": "verifying sha256 digest"}) + "\n"
        if name not in MODELS:
            MODELS.append(name)
        yield json.dumps({"status": "success"}) + "\n"

    return StreamingResponse(stream(), media_type="application/x-ndjson")


@app.get("/api/version")
async def version():
    return {"version": "0.0.0-mock"}


@app.get("/api/tags")
async def tags():
    def entry(name):
        embed = "embed" in name
        return {
            "name": name,
            "size": 274_000_000 if embed else 2_019_000_000,
            "details": {
                "family": "nomic-bert" if embed else name.split(":")[0],
                "families": ["nomic-bert"] if embed else ["llama"],
                "parameter_size": "137M" if embed else name.split(":")[1].upper(),
                "quantization_level": "F16" if embed else "Q4_K_M",
            },
        }

    return {"models": [entry(m) for m in MODELS]}


def vectorize(text: str, dim: int = 256) -> list[float]:
    """Hashed bag of words: texts that share words get similar vectors."""
    v = np.zeros(dim)
    for w in re.findall(r"[a-zçğıöşü]{3,}", text.lower()):
        v[int(hashlib.md5(w.encode()).hexdigest(), 16) % dim] += 1
    return v.tolist()


@app.post("/api/embed")
async def embed(req: Request):
    body = await req.json()
    if not any(m.startswith(body["model"]) for m in MODELS) or "nomic" not in body["model"]:
        return JSONResponse({"error": f"model \"{body['model']}\" not found, try pulling it first"}, 404)
    texts = body["input"] if isinstance(body["input"], list) else [body["input"]]
    return {"model": body["model"], "embeddings": [vectorize(t) for t in texts]}


@app.post("/api/chat")
async def chat(req: Request):
    body = await req.json()
    if body["model"] not in MODELS:
        return JSONResponse({"error": f"model \"{body['model']}\" not found, try pulling it first"}, 404)
    system = body["messages"][0]["content"]
    question = body["messages"][-1]["content"]
    if "[1]" in system:
        answer = (
            "According to the document, **the answer is in the uploaded file** [1].\n\n"
            "- First point taken from the passage [1]\n- Second point from another passage [2]\n\n"
            f"_(mock answer to: {question})_"
        )
    else:
        answer = (
            f"Here is a mock answer to: *{question}*\n\n"
            "1. Local models run on your own hardware\n2. No data leaves the machine\n\n"
            "```python\ndef is_palindrome(s: str) -> bool:\n    s = s.lower()\n    return s == s[::-1]\n```\n"
            "Inline `code` works too."
        )
    tokens = re.findall(r"\S+\s*|\s+", answer)

    async def stream():
        start = time.perf_counter()
        await asyncio.sleep(0.4)  # pretend prompt processing
        for t in tokens:
            yield json.dumps({"model": body["model"], "message": {"role": "assistant", "content": t}, "done": False}) + "\n"
            await asyncio.sleep(0.03)
        dur = time.perf_counter() - start
        yield json.dumps(
            {
                "model": body["model"],
                "message": {"role": "assistant", "content": ""},
                "done": True,
                "total_duration": int(dur * 1e9),
                "load_duration": 12_000_000,
                "prompt_eval_count": sum(len(m["content"]) // 4 for m in body["messages"]),
                "eval_count": len(tokens),
                "eval_duration": int((dur - 0.4) * 1e9),
            }
        ) + "\n"

    return StreamingResponse(stream(), media_type="application/x-ndjson")
