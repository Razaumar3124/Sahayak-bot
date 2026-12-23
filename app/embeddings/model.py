"""The multilingual-e5-small model. The only place that adds its `query: ` and `passage: ` prefixes."""

import asyncio
import threading
from functools import lru_cache

from app.config import EMBEDDING_MAX_TOKENS, EMBEDDING_MODEL

QUERY_PREFIX = 'query: '
PASSAGE_PREFIX = 'passage: '


class Embedder:
    """Loads the model once. Safe to share between requests."""

    def __init__(self):
        # Imported here because it is slow and most commands do not need it.
        from sentence_transformers import SentenceTransformer
        from transformers.utils import logging as transformers_logging

        transformers_logging.disable_progress_bar()
        try:
            self._model = SentenceTransformer(EMBEDDING_MODEL, device='cpu', local_files_only=True)
        except OSError:
            self._model = SentenceTransformer(EMBEDDING_MODEL, device='cpu')
        self._lock = threading.Lock()  # The tokenizer cannot be used by two threads at once.
        self._cached_query = lru_cache(maxsize=256)(lambda text: self._encode([QUERY_PREFIX + text])[0])

    def _encode(self, texts: list[str]) -> list[list[float]]:
        with self._lock:
            return self._model.encode(texts, normalize_embeddings=True, show_progress_bar=False).tolist()

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        return self._encode([PASSAGE_PREFIX + text for text in texts])

    async def embed_query(self, text: str) -> list[float]:
        return await asyncio.to_thread(self._cached_query, text)

    def too_long(self, text: str) -> bool:
        """Whether the model would silently cut off this scheme text."""
        return len(self._model.tokenizer(PASSAGE_PREFIX + text, truncation=False)['input_ids']) > EMBEDDING_MAX_TOKENS
