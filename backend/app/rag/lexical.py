"""Okapi BM25 keyword scoring.

IT incident text is full of exact identifiers (ORA-12170, UCP-29, HTTP 504, host names)
that dense embeddings blur together. BM25 rewards exact token matches, so the retriever
combines it with dense similarity. It also serves as the degraded fallback when the vector
index or the embedding model is unavailable.
"""
from __future__ import annotations

import math
import re
from collections import Counter

_TOKEN = re.compile(r"[a-z0-9]+(?:[-_.][a-z0-9]+)*")
STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "have", "in", "is", "it", "its",
    "of", "on", "or", "that", "the", "this", "to", "was", "were", "will", "with", "our", "we", "us", "you",
    "your", "they", "their", "can", "not", "no", "please", "investigate", "any", "all", "when", "after",
    "use", "if", "do", "does", "what", "which", "how", "i", "my", "me", "been", "being", "than", "then",
    "there", "these", "those", "so", "such", "but", "into", "out", "up", "down", "also",
}


def tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    for tok in _TOKEN.findall(text.lower()):
        if tok in STOPWORDS:
            continue
        tokens.append(tok)
        if "-" in tok or "_" in tok or "." in tok:
            # also index the parts: "ora-12170" -> "ora", "12170"
            tokens.extend(p for p in re.split(r"[-_.]", tok) if p and p not in STOPWORDS)
    return tokens


class BM25Index:
    def __init__(self, docs: dict[str, str], k1: float = 1.5, b: float = 0.75) -> None:
        self.k1, self.b = k1, b
        self.tfs: dict[str, Counter] = {}
        self.lengths: dict[str, int] = {}
        df: Counter = Counter()
        for doc_id, text in docs.items():
            toks = tokenize(text)
            tf = Counter(toks)
            self.tfs[doc_id] = tf
            self.lengths[doc_id] = len(toks)
            df.update(tf.keys())
        self.n = len(docs)
        self.avgdl = (sum(self.lengths.values()) / self.n) if self.n else 0.0
        self.idf = {t: math.log(1 + (self.n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def _idf(self, term: str) -> float:
        # Terms never seen in the corpus get the maximum idf: they carry information the
        # knowledge base does not have, so they lower the normalised score.
        return self.idf.get(term, math.log(1 + (self.n + 0.5) / 0.5))

    def scores(self, query: str, candidates: set[str] | None = None, normalized: bool = True) -> dict[str, float]:
        """BM25 per document.

        With ``normalized=True`` each score is divided by its theoretical maximum for this
        query (every query term present with saturated term frequency), giving a value in
        [0, 1] that is independent of query length. This lets one relevance threshold work
        for both short searches and long incident descriptions.
        """
        q = list(dict.fromkeys(tokenize(query)))  # unique, order preserved
        if not q:
            return {}
        max_score = sum(self._idf(t) for t in q) * (self.k1 + 1)
        out: dict[str, float] = {}
        ids = candidates if candidates is not None else self.tfs.keys()
        for doc_id in ids:
            tf = self.tfs.get(doc_id)
            if not tf:
                continue
            dl = self.lengths[doc_id] or 1
            s = 0.0
            for t in q:
                f = tf.get(t)
                if not f:
                    continue
                s += self._idf(t) * (f * (self.k1 + 1)) / (f + self.k1 * (1 - self.b + self.b * dl / (self.avgdl or 1)))
            if s > 0:
                out[doc_id] = s / max_score if normalized else s
        return out
