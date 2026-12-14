"""Small async wrapper around the Ollama REST API (https://github.com/ollama/ollama/blob/main/docs/api.md)."""
import json
import re
from typing import AsyncIterator

import httpx


class OllamaError(Exception):
    """Raised when Ollama is unreachable or answers with an error."""


NOT_RUNNING = (
    "Can't reach Ollama. Make sure the Ollama app is open, or run `ollama serve` in a terminal."
)


def _error_from_response(status: int, body: bytes) -> OllamaError:
    try:
        message = json.loads(body).get("error", "")
    except (ValueError, AttributeError):
        message = body.decode(errors="ignore")
    missing = re.search(r'model "?([^"\s]+)"? not found', message)
    if missing:
        name = missing.group(1)
        message = f'The model "{name}" isn\'t installed. Download it with `ollama pull {name}`.'
    return OllamaError(message or f"Ollama returned HTTP {status}")


class OllamaClient:
    def __init__(self, base_url: str):
        self.base_url = base_url
        self.http = httpx.AsyncClient(
            base_url=base_url,
            # Loading a model the first time can take a while, so the read timeout is generous.
            timeout=httpx.Timeout(connect=5.0, read=600.0, write=60.0, pool=5.0),
        )

    async def close(self) -> None:
        await self.http.aclose()

    async def version(self) -> str:
        try:
            r = await self.http.get("/api/version")
            r.raise_for_status()
            return r.json().get("version", "unknown")
        except httpx.HTTPError as exc:
            raise OllamaError(NOT_RUNNING) from exc

    async def list_models(self) -> list[dict]:
        try:
            r = await self.http.get("/api/tags")
        except httpx.HTTPError as exc:
            raise OllamaError(NOT_RUNNING) from exc
        if r.status_code != 200:
            raise _error_from_response(r.status_code, r.content)
        models = []
        for m in r.json().get("models", []):
            details = m.get("details") or {}
            name = m.get("name", "")
            families = " ".join(details.get("families") or [details.get("family", "")]).lower()
            models.append(
                {
                    "name": name,
                    "size_gb": round(m.get("size", 0) / 1e9, 2),
                    "parameters": details.get("parameter_size", ""),
                    "quantization": details.get("quantization_level", ""),
                    "family": details.get("family", ""),
                    "is_embedding": "embed" in name.lower() or "bert" in families,
                }
            )
        return models

    async def chat_stream(
        self, model: str, messages: list[dict], temperature: float
    ) -> AsyncIterator[dict]:
        """Yield Ollama's streamed chat chunks. The last chunk has done=True and the timing stats."""
        payload = {
            "model": model,
            "messages": messages,
            "stream": True,
            "options": {"temperature": temperature},
        }
        try:
            async with self.http.stream("POST", "/api/chat", json=payload) as r:
                if r.status_code != 200:
                    raise _error_from_response(r.status_code, await r.aread())
                async for line in r.aiter_lines():
                    if not line.strip():
                        continue
                    chunk = json.loads(line)
                    if "error" in chunk:
                        raise OllamaError(chunk["error"])
                    yield chunk
        except httpx.HTTPError as exc:
            raise OllamaError(NOT_RUNNING) from exc

    async def pull_stream(self, model: str) -> AsyncIterator[dict]:
        """Download a model. Yields progress like {"status": "pulling…", "total": n, "completed": m}."""
        try:
            async with self.http.stream(
                "POST", "/api/pull", json={"model": model, "name": model, "stream": True}, timeout=None
            ) as r:
                if r.status_code != 200:
                    raise _error_from_response(r.status_code, await r.aread())
                async for line in r.aiter_lines():
                    if line.strip():
                        chunk = json.loads(line)
                        if "error" in chunk:
                            raise OllamaError(chunk["error"])
                        yield chunk
        except httpx.HTTPError as exc:
            raise OllamaError(NOT_RUNNING) from exc

    async def embed(self, model: str, texts: list[str], batch_size: int = 32) -> list[list[float]]:
        """Return one embedding vector per text."""
        vectors: list[list[float]] = []
        try:
            for i in range(0, len(texts), batch_size):
                batch = texts[i : i + batch_size]
                r = await self.http.post("/api/embed", json={"model": model, "input": batch})
                if r.status_code == 404 and b"model" not in r.content.lower():
                    # Older Ollama versions only have /api/embeddings (one text per call).
                    for text in batch:
                        r2 = await self.http.post(
                            "/api/embeddings", json={"model": model, "prompt": text}
                        )
                        if r2.status_code != 200:
                            raise _error_from_response(r2.status_code, r2.content)
                        vectors.append(r2.json()["embedding"])
                    continue
                if r.status_code != 200:
                    raise _error_from_response(r.status_code, r.content)
                vectors.extend(r.json()["embeddings"])
        except httpx.HTTPError as exc:
            raise OllamaError(NOT_RUNNING) from exc
        return vectors
