"""api/server.py - stdlib HTTP API with token-bucket rate limiting.

No Flask needed - runs on Termux as-is:
    python api/server.py --port 8000

Endpoints:
    GET  /health                 -> {"status": "ok", "docs": N}
    POST /ingest   {"text": ...} -> {"doc_id": ..., "redacted": n}
    POST /query    {"doc_id": ..., "query": ..., "mode": "strict|open"}
                                 -> {"outcome": "answer|abstain", "user_message": ..., "reason_code": ...}
Every /query is written to data/results.db (the DB-side reason string).
"""
import os
import sys
import json
import time
import argparse
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ingest.chunk import chunk_document
from rag.abstain import decide, log_result

DB_PATH = os.getenv("RAG_DB", "data/results.db")

# ---------------- rate limiting (token bucket per client IP) --------------
RATE_CAPACITY = float(os.getenv("RATE_CAPACITY", "10"))    # burst size
RATE_REFILL = float(os.getenv("RATE_REFILL", "2"))         # tokens per second
_buckets = {}


def allow_request(client_ip: str) -> bool:
    now = time.monotonic()
    tokens, last = _buckets.get(client_ip, (RATE_CAPACITY, now))
    tokens = min(RATE_CAPACITY, tokens + (now - last) * RATE_REFILL)
    _buckets[client_ip] = (tokens, now)
    if tokens >= 1.0:
        _buckets[client_ip] = (tokens - 1.0, now)
        return True
    return False


class RateLimitedHandler(BaseHTTPRequestHandler):
    docs = {}   # doc_id -> sanitized chunks
    _next_id = 1

    # ---- helpers ----
    def _json(self, code: int, payload: dict):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length", 0))
            return json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            return {}

    def log_message(self, fmt, *args):
        pass  # quiet; use data/logs/server.log if needed

    # ---- routing ----
    def do_GET(self):
        if self.path == "/health":
            self._json(200, {"status": "ok", "docs": len(self.docs)})
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):
        if not allow_request(self.client_address[0]):
            self._json(429, {"error": "rate limit exceeded", "retry_after_seconds": 1})
            return
        body = self._read_body()
        if self.path == "/ingest":
            text = body.get("text", "")
            rep = chunk_document(text, audit_path="data/logs/audit.jsonl")
            doc_id = f"doc_{self._next_id}"
            self._next_id += 1
            self.docs[doc_id] = [c["text"] for c in rep["chunks"]]
            self._json(200, {"doc_id": doc_id, "chunks": rep["n_chunks"],
                             "redacted": rep["n_redacted"]})
        elif self.path == "/query":
            doc_id = body.get("doc_id", "")
            mode = body.get("mode", "strict")
            if doc_id not in self.docs:
                self._json(404, {"error": "unknown doc_id"})
                return
            rec = decide(body.get("query", ""), self.docs[doc_id], mode)
            rec["query"] = body.get("query", "")
            log_result(DB_PATH, rec)
            self._json(200, {
                "outcome": rec["outcome"],
                "user_message": rec.get("user_message") or "ANSWERED - context attached for LLM step",
                "reason_code": rec.get("reason_code"),
                "best_score": rec["best_score"],
                "context": rec.get("context"),
            })
        else:
            self._json(404, {"error": "not found"})


def run(port: int = 8000):
    os.makedirs("data/logs", exist_ok=True)
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", port), RateLimitedHandler)
    print(f"secure-rag-guard API on http://127.0.0.1:{port} "
          f"(rate: {RATE_REFILL}/s, burst {RATE_CAPACITY})")
    server.serve_forever()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    args = ap.parse_args()
    run(args.port)
