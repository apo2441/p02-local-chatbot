"""PDF question answering (Retrieval-Augmented Generation).

Pipeline: PDF -> text per page -> overlapping chunks -> embeddings (Ollama)
-> stored in memory -> for each question, embed it and pick the most similar chunks
-> those chunks are put into the prompt so the model answers from the document.
"""
import io
import re
import time
import uuid
from dataclasses import dataclass, field

import numpy as np
from pypdf import PdfReader


@dataclass
class Chunk:
    text: str
    page: int


@dataclass
class Document:
    id: str
    name: str
    pages: int
    chunks: list[Chunk]
    vectors: np.ndarray  # shape (n_chunks, dim), rows normalized to length 1
    created: float = field(default_factory=time.time)

    def summary(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "pages": self.pages,
            "chunks": len(self.chunks),
            "characters": sum(len(c.text) for c in self.chunks),
        }


def extract_pages(pdf_bytes: bytes) -> tuple[list[tuple[int, str]], int]:
    """Return ([(page_number, text), ...], total_pages) for the pages that have text.

    Page numbers start at 1. Scanned PDFs (images only) have no text and give an empty list.
    """
    reader = PdfReader(io.BytesIO(pdf_bytes))
    pages = []
    for i, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ""
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{2,}", "\n", text).strip()
        if text:
            pages.append((i, text))
    return pages, len(reader.pages)


def chunk_pages(pages: list[tuple[int, str]], size: int, overlap: int) -> list[Chunk]:
    """Split each page into chunks of about `size` characters that overlap by about `overlap`.

    Chunks never cross a page boundary, so every chunk can be cited with one page number.
    """
    chunks: list[Chunk] = []
    for page_no, text in pages:
        words = text.split()
        current: list[str] = []
        length = 0
        for word in words:
            current.append(word)
            length += len(word) + 1
            if length >= size:
                chunks.append(Chunk(" ".join(current), page_no))
                # Keep the last words (about `overlap` characters) as the start of the next chunk.
                tail, tail_len = [], 0
                for w in reversed(current):
                    if tail_len + len(w) + 1 > overlap:
                        break
                    tail.insert(0, w)
                    tail_len += len(w) + 1
                current, length = tail, tail_len
        if current and (not chunks or chunks[-1].page != page_no or length > overlap):
            chunks.append(Chunk(" ".join(current), page_no))
    return chunks


def normalize(vectors: list[list[float]]) -> np.ndarray:
    arr = np.asarray(vectors, dtype=np.float32)
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return arr / norms


def doc_prefix(model: str) -> str:
    # nomic-embed-text was trained with these task prefixes and retrieves better with them.
    return "search_document: " if "nomic" in model else ""


def query_prefix(model: str) -> str:
    return "search_query: " if "nomic" in model else ""


class DocumentStore:
    """Keeps uploaded documents and their vectors in memory while the server runs."""

    def __init__(self) -> None:
        self.docs: dict[str, Document] = {}

    def add(self, name: str, pages: int, chunks: list[Chunk], vectors: list[list[float]]) -> Document:
        # Uploading a file with the same name again replaces the old copy.
        for old in [d.id for d in self.docs.values() if d.name == name]:
            del self.docs[old]
        doc = Document(uuid.uuid4().hex[:8], name, pages, chunks, normalize(vectors))
        self.docs[doc.id] = doc
        return doc

    def remove(self, doc_id: str) -> bool:
        return self.docs.pop(doc_id, None) is not None

    def summaries(self) -> list[dict]:
        return [d.summary() for d in sorted(self.docs.values(), key=lambda d: d.created)]

    def __len__(self) -> int:
        return len(self.docs)

    def search(self, query_vector: list[float], k: int, min_similarity: float) -> list[dict]:
        """Cosine similarity search over all chunks of all documents."""
        q = normalize([query_vector])[0]
        hits = []
        for doc in self.docs.values():
            scores = doc.vectors @ q
            for idx in np.argsort(-scores)[:k]:
                score = float(scores[idx])
                if score >= min_similarity:
                    chunk = doc.chunks[idx]
                    hits.append(
                        {"doc": doc.name, "page": chunk.page, "score": round(score, 3), "text": chunk.text}
                    )
        hits.sort(key=lambda h: -h["score"])
        return hits[:k]


def build_context(hits: list[dict]) -> str:
    parts = [f"[{i}] ({h['doc']}, page {h['page']})\n{h['text']}" for i, h in enumerate(hits, start=1)]
    return "\n\n".join(parts)
