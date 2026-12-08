"""Local sentence embeddings (static Model2Vec vectors, numpy only, no API, no GPU).

Used for semantic search, cross-run deduplication, corroboration and
contradiction candidate retrieval, and complaint/demand clustering.
If the model cannot be loaded (offline first run, DOS_EMBED_MODEL=none) every
caller falls back to lexical/LSA methods; nothing fails. See ADR-0006."""
from __future__ import annotations

import logging
import os
import threading

import numpy as np

log = logging.getLogger(__name__)
MODEL_NAME = os.environ.get("DOS_EMBED_MODEL", "minishlab/potion-base-32M")
_lock = threading.Lock()
_model = None
_failed = False


def model():
    global _model, _failed
    if _model is not None or _failed or MODEL_NAME == "none":
        return _model
    with _lock:
        if _model is None and not _failed:
            try:
                from model2vec import StaticModel
                # model2vec re-downloads on every load by default; use the cached copy (baked into the
                # Docker image) so a restart needs no network.
                _model = StaticModel.from_pretrained(MODEL_NAME, force_download=False)
            except Exception as e:  # offline / missing package → degrade, never crash
                log.warning("embedding model unavailable (%s); falling back to lexical methods", e)
                _failed = True
    return _model


def available() -> bool:
    return model() is not None


def encode(texts: list[str]) -> np.ndarray | None:
    m = model()
    if m is None or not texts:
        return None
    v = np.asarray(m.encode([t[:2000] for t in texts]), dtype=np.float32)
    v /= np.linalg.norm(v, axis=1, keepdims=True) + 1e-9
    return v


def to_blob(v: np.ndarray) -> bytes:
    return v.astype(np.float16).tobytes()


def from_blob(b: bytes | None) -> np.ndarray | None:
    if not b:
        return None
    return np.frombuffer(b, dtype=np.float16).astype(np.float32)


def name() -> str:
    return MODEL_NAME if available() else "unavailable"
