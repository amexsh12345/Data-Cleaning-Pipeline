"""Digest-based exact deduplication and candidate-verified MinHash LSH."""

from __future__ import annotations

import hashlib
import re
import unicodedata


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def exact_keys(result: dict, mode: str) -> list[str]:
    record = result["record"]
    if mode == "none":
        return []
    if mode == "id" and (
        not isinstance(record.get("id"), (str, int))
        or isinstance(record.get("id"), bool)
        or str(record["id"]).strip() == ""
    ):
        raise ValueError("ID dedup requires a nonempty string or integer id")
    keys = []
    if mode in {"id", "id_or_text"} and record.get("id") is not None:
        keys.append("id:" + digest(str(record["id"])))
    if mode == "raw":
        keys.append("raw:" + result["raw_text_hash"])
    if mode in {"normalized", "id_or_text", "fingerprint"}:
        normalized = " ".join(unicodedata.normalize("NFKC", result["text"]).casefold().split())
        keys.append("text:" + digest(normalized))
    return keys


def shingles(text: str, size: int = 3) -> set[str]:
    text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text).casefold())
    if not text:
        return set()
    if len(text) < size:
        return {text}
    return {text[i : i + size] for i in range(len(text) - size + 1)}


def jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a or b else 0.0


class MinHashDeduplicator:
    """In-memory index of representatives; LSH recall is probabilistic."""

    def __init__(self, threshold=0.85, num_perm=128, shingle_size=3, min_chars=12, seed=42):
        from datasketch import MinHash, MinHashLSH

        self.MinHash = MinHash
        self.lsh = MinHashLSH(threshold=threshold, num_perm=num_perm)
        self.threshold, self.num_perm, self.size = threshold, num_perm, shingle_size
        self.min_chars, self.seed = min_chars, seed
        self.sets: dict[str, set] = {}

    def _signature(self, values: set):
        signature = self.MinHash(num_perm=self.num_perm, seed=self.seed)
        signature.update_batch([s.encode("utf-8") for s in sorted(values)])
        return signature

    def find(self, text: str) -> tuple[str, float] | None:
        if len(text.strip()) < self.min_chars:
            return None
        values = shingles(text, self.size)
        if not values:
            return None
        matches = [
            (uid, jaccard(values, self.sets[uid])) for uid in sorted(self.lsh.query(self._signature(values)))
        ]
        matches = [(uid, score) for uid, score in matches if score >= self.threshold]
        return max(matches, key=lambda x: (x[1], x[0])) if matches else None

    def add(self, uid: str, text: str) -> None:
        if len(text.strip()) < self.min_chars:
            return
        values = shingles(text, self.size)
        if values:
            self.lsh.insert(uid, self._signature(values))
            self.sets[uid] = values


class SemanticDeduplicator:
    """Exact cosine search for small datasets; O(Nd) search, O(Nd) RAM."""

    def __init__(self, model=None, threshold=0.95, encoder=None, device="cpu", local_files_only=True):
        if encoder is None:
            from sentence_transformers import SentenceTransformer

            encoder = SentenceTransformer(model, device=device, local_files_only=local_files_only)
        self.encoder, self.threshold = encoder, threshold
        self.ids, self.vectors = [], []

    def vector(self, text):
        import numpy as np

        value = np.asarray(self.encoder.encode([text], normalize_embeddings=True)[0], dtype=np.float32)
        norm = float(np.linalg.norm(value))
        return value / max(norm, 1e-12)

    def find(self, text):
        import numpy as np

        if not self.vectors:
            return None
        vector = self.vector(text)
        scores = np.asarray(self.vectors) @ vector
        index = int(scores.argmax())
        score = float(scores[index])
        return (self.ids[index], score) if score >= self.threshold else None

    def add(self, uid, text):
        self.ids.append(uid)
        self.vectors.append(self.vector(text))
