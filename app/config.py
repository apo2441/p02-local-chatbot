"""Settings for the local chatbot. Every value can be overridden with an environment variable."""
import os

# Where Ollama is running. It listens on this address by default after installation.
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")

# Chat model picked by default in the UI (any model you have pulled with `ollama pull` works).
DEFAULT_CHAT_MODEL = os.getenv("CHAT_MODEL", "llama3.2:3b")

# Model used to turn PDF text into vectors for retrieval (RAG).
EMBED_MODEL = os.getenv("EMBED_MODEL", "nomic-embed-text")

# How PDFs are split before embedding (in characters).
CHUNK_SIZE = int(os.getenv("CHUNK_SIZE", "900"))
CHUNK_OVERLAP = int(os.getenv("CHUNK_OVERLAP", "150"))

# How many PDF passages are given to the model with each question,
# and the minimum similarity a passage needs to be used.
TOP_K = int(os.getenv("TOP_K", "4"))
MIN_SIMILARITY = float(os.getenv("MIN_SIMILARITY", "0.30"))

# How many earlier chat messages are sent back to the model as memory.
HISTORY_LIMIT = int(os.getenv("HISTORY_LIMIT", "20"))

# Models offered as one-click downloads in the page: (Ollama name, label, approximate size).
SUGGESTED_MODELS = [
    ("llama3.2:3b", "Llama 3.2 · 3B", "2.0 GB"),
    ("qwen2.5:7b", "Qwen 2.5 · 7B", "4.7 GB"),
    ("gemma3:4b", "Gemma 3 · 4B", "3.3 GB"),
]
EMBED_MODEL_SIZE = "0.3 GB"

MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "25"))

SYSTEM_PROMPT = (
    "You are LocalChat, a helpful assistant that runs fully offline on the user's own computer "
    "through an open-source language model. Answer clearly and concisely. Use Markdown for lists "
    "and code when it helps."
)

RAG_INSTRUCTIONS = (
    "The user has uploaded documents. Below are the passages from them that best match the "
    "question, numbered [1], [2], and so on. Base your answer on these passages and cite them "
    "with their numbers, like [1]. If the passages do not contain the answer, say that the "
    "document does not cover it, and only then add what you know in general."
)
