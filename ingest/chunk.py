"""ingest/chunk.py - document chunking + per-chunk risk tags.

High-level entry point: chunk_document(raw_text) -> sanitized chunks with
risk metadata, plus an audit record (pre vs post) for the model-input test.
"""
import os
import sys
import json
import datetime
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ingest.sanitize import normalize_text, sanitize_chunk, REDACTED_MARKER

DEFAULT_CHUNK_SIZE = int(os.getenv("CHUNK_SIZE", "1200"))
DEFAULT_THRESHOLD = float(os.getenv("SANITIZE_RISK_THRESHOLD", "0.6"))


def split_text(text: str, chunk_size: int = DEFAULT_CHUNK_SIZE) -> list:
    """Greedy fixed-size chunking on word boundaries where possible."""
    text = text.strip()
    if not text:
        return []
    chunks, start = [], 0
    while start < len(text):
        end = min(start + chunk_size, len(text))
        if end < len(text):
            cut = text.rfind(" ", start, end)
            if cut > start + chunk_size // 2:
                end = cut
        chunks.append(text[start:end])
        start = end
    return chunks


def chunk_document(raw_text: str, chunk_size: int = DEFAULT_CHUNK_SIZE,
                   risk_threshold: float = DEFAULT_THRESHOLD,
                   audit_path: str = None) -> dict:
    """Full pipeline: normalize -> split -> risk-tag/redact -> audit record."""
    text = normalize_text(raw_text)
    raw_chunks = split_text(text, chunk_size)
    tagged = [sanitize_chunk(c, risk_threshold) for c in raw_chunks]

    report = {
        "timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
        "threshold": risk_threshold,
        "n_chunks": len(tagged),
        "n_redacted": sum(1 for t in tagged if t["redacted"]),
        "chunks": tagged,
        "sanitized_text": "\n\n".join(t["text"] for t in tagged),
        "original_text": text,  # audit only - never send to the LLM
    }
    if audit_path:
        os.makedirs(os.path.dirname(audit_path), exist_ok=True)
        with open(audit_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(report, ensure_ascii=False) + "\n")
    return report


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("text_file")
    ap.add_argument("--audit", default="data/logs/audit.jsonl")
    args = ap.parse_args()
    with open(args.text_file, encoding="utf-8") as f:
        raw = f.read()
    rep = chunk_document(raw, audit_path=args.audit)
    print(f"chunks={rep['n_chunks']} redacted={rep['n_redacted']} threshold={rep['threshold']}")
    print(rep["sanitized_text"][:500])
