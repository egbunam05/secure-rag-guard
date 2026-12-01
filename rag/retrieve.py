"""rag/retrieve.py - similarity search with 0.6/0.4 threshold modes.

Lexical containment is the stdlib default so the project runs on Termux with
zero pip installs. Swap in embedding cosine similarity behind retrieve() when
you wire up an embeddings API - the interface (query, chunks) -> (score, hits)
does not change.
"""
import os
import re

THRESHOLDS = {"strict": 0.6, "open": 0.4}
MODE = os.getenv("RAG_MODE", "strict")

STOPWORDS = set("""a an the and or of to in on for with is are was were be been has have had do does
did will would can could should may might must i you he she it we they this that these those what which
who whom how when where why not no yes than then so such more most many much""".split())


def tokenize(s: str) -> set:
    return {t for t in re.findall(r"[a-z0-9]+", s.lower()) if t not in STOPWORDS}


def containment(query_terms: set, chunk_terms: set) -> float:
    """Fraction of query terms present in the chunk."""
    if not query_terms:
        return 0.0
    return len(query_terms & chunk_terms) / len(query_terms)


def retrieve(query: str, chunks: list, top_k: int = 3) -> tuple:
    """Return (best_score, ranked [(score, chunk), ...]). Chunks are pre-sanitized."""
    q = tokenize(query)
    ranked = sorted(((containment(q, tokenize(c)), c) for c in chunks), key=lambda x: -x[0])
    return (ranked[0][0] if ranked else 0.0), ranked[:top_k]
