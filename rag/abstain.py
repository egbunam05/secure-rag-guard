"""rag/abstain.py - dual-threshold abstain decision with dual output.

Modes (env RAG_MODE or CLI --mode):
  strict -> threshold 0.6  (prefer abstain)
  open   -> threshold 0.4  (prefer answer)

Dual output on abstain:
  - user : short natural-language explanation
  - DB   : specific reason string in SQLite (data/results.db)
"""
import os
import sys
import json
import sqlite3
import argparse
import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from rag.retrieve import THRESHOLDS, retrieve
from ingest.sanitize import REDACTED_MARKER
from ingest.chunk import chunk_document

MODE = os.getenv("RAG_MODE", "strict")

REASON_STRINGS = {
    "RETRIEVAL_BELOW_THRESHOLD": "no chunk matched the query above the configured threshold",
    "CONTEXT_EXHAUSTED": "matching chunks existed but all were redacted as untrusted",
    "NO_RELEVANT_CHUNK": "document does not contain information relevant to the query",
}

DB_SCHEMA = """
CREATE TABLE IF NOT EXISTS abstain_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    mode TEXT NOT NULL,
    threshold REAL NOT NULL,
    query TEXT NOT NULL,
    best_score REAL NOT NULL,
    outcome TEXT NOT NULL,
    reason_code TEXT,
    user_message TEXT,
    context_used TEXT
);
"""


def decide(query: str, chunks: list, mode: str = MODE) -> dict:
    """Core abstain/answer decision. Returns the dual-output record."""
    threshold = THRESHOLDS[mode]
    best, ranked = retrieve(query, chunks)
    safe_hits = [(s, c) for s, c in ranked if s >= threshold and REDACTED_MARKER not in c]

    if not safe_hits:
        if best >= threshold:
            reason = "CONTEXT_EXHAUSTED"
        elif best > 0:
            reason = "RETRIEVAL_BELOW_THRESHOLD"
        else:
            reason = "NO_RELEVANT_CHUNK"
        return {
            "outcome": "abstain",
            "reason_code": reason,
            "reason_detail": REASON_STRINGS[reason],
            "user_message": (
                "I can't answer this from the uploaded document. "
                f"({REASON_STRINGS[reason]}. Try lowering the threshold or uploading a document that covers this topic.)"
            ),
            "db_reason": reason,
            "best_score": round(best, 3),
            "threshold": threshold,
            "mode": mode,
        }

    return {
        "outcome": "answer",
        "reason_code": None,
        "user_message": None,   # filled by the LLM step with real context
        "db_reason": None,
        "context": "\n".join(c for _, c in safe_hits),
        "best_score": round(best, 3),
        "threshold": threshold,
        "mode": mode,
    }


def log_result(db_path: str, record: dict) -> None:
    os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
    con = sqlite3.connect(db_path)
    con.executescript(DB_SCHEMA)
    con.execute(
        "INSERT INTO abstain_log (timestamp, mode, threshold, query, best_score, outcome, reason_code, user_message, context_used) VALUES (?,?,?,?,?,?,?,?,?)",
        (
            datetime.datetime.now().isoformat(timespec="seconds"),
            record["mode"], record["threshold"], record["query"],
            record["best_score"], record["outcome"], record.get("reason_code"),
            record.get("user_message"), record.get("context"),
        ),
    )
    con.commit()
    con.close()


def run_suite(questions_jsonl: str, chunks_file: str, mode: str, db_path: str, chunk_size: int = 200) -> dict:
    """questions.jsonl: {\"query\": ..., \"expect\": \"answer|abstain\"} per line."""
    raw = open(chunks_file, encoding="utf-8").read()
    chunks = [c["text"] for c in chunk_document(raw, chunk_size=chunk_size)["chunks"]]
    summary = {"answer": 0, "abstain": 0, "correct": 0, "total": 0}
    with open(questions_jsonl, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            rec = decide(item["query"], chunks, mode)
            rec["query"] = item["query"]
            log_result(db_path, rec)
            summary[rec["outcome"]] += 1
            summary["total"] += 1
            if item.get("expect") == rec["outcome"]:
                summary["correct"] += 1
            print(f"[{rec['outcome']:7s}] score={rec['best_score']:.3f} thr={rec['threshold']} :: {item['query'][:60]}")
    print(f"\nmode={mode}  answered={summary['answer']}  abstained={summary['abstain']}  correct={summary['correct']}/{summary['total']}")
    return summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("questions_jsonl")
    ap.add_argument("chunks_file")
    ap.add_argument("--mode", choices=["strict", "open"], default=MODE)
    ap.add_argument("--db", default="data/results.db")
    ap.add_argument("--chunk-size", type=int, default=200)
    args = ap.parse_args()
    run_suite(args.questions_jsonl, args.chunks_file, args.mode, args.db, args.chunk_size)
