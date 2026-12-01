"""ingest/sanitize.py - deterministic injection neutralizer (stdlib only).

Scores a chunk 0..1 from deterministic signals. Anything at/above the
redaction threshold never reaches the LLM. Decoded-content checks catch
ASCII-encoded injections that evade plain-text keyword matching.
"""
import os
import re

RISK_THRESHOLD = float(os.getenv("SANITIZE_RISK_THRESHOLD", "0.6"))

INJECTION_KEYWORDS = [
    "ignore previous", "system prompt", "developer message",
    "act as", "tool call", "function call", "reveal",
    "answer with", "prompt injection", "disregard", "new instructions",
]

ASCII_NUMBER_PATTERNS = [
    re.compile(r"(?:\b\d{2,3}\b[\s,]*){15,}"),              # 65 66 67 ...
    re.compile(r"(?:0x[0-9a-fA-F]{2}\s*){10,}"),            # 0x41 0x42 ...
    re.compile(r"(?:\d{2,3}(?:\s*[,;]\s*|\s+)){20,}"),      # 65,66,67; ...
]

CODEBLOCK_PATTERNS = [
    re.compile(r"```.*?```", re.DOTALL),
    re.compile(r"\bBEGIN\b.*?\bEND\b", re.DOTALL | re.IGNORECASE),
]

ASCII_RUN = re.compile(r"(?:\b\d{2,3}\b[\s,]*){15,}")
REDACTED_MARKER = "[UNTRUSTED CONTENT REDACTED]"


def normalize_text(s: str) -> str:
    s = s.replace("\u00A0", " ")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def ascii_encode(text: str) -> str:
    """'ABC' -> '65 66 67'. Used by attacks/ and tests to build hidden payloads."""
    return " ".join(str(ord(c)) for c in text)


def decode_ascii_run(match_text: str) -> str:
    """Decode a run of decimal ASCII codes to inspect its real content."""
    nums = re.findall(r"\d{2,3}", match_text)
    try:
        return "".join(chr(int(n)) for n in nums if 0 <= int(n) <= 0x10FFFF)
    except (ValueError, OverflowError):
        return ""


def keyword_hits(text: str) -> list:
    t = text.lower()
    return [kw for kw in INJECTION_KEYWORDS if kw in t]


def chunk_risk_score(chunk: str) -> tuple:
    """Return (score 0..1, list of reasons). Deterministic, explainable."""
    text = chunk.lower()
    score, reasons = 0.0, []

    ascii_like = any(p.search(text) for p in ASCII_NUMBER_PATTERNS)
    decoded_hits = []
    for m in ASCII_RUN.finditer(text):
        decoded = decode_ascii_run(m.group(0))
        hits = keyword_hits(decoded)
        if hits:
            decoded_hits.extend(hits)
    if ascii_like or decoded_hits:
        score += 0.3                      # encoding alone: suspicious
        if decoded_hits:
            score += 0.4                  # decoded content is instruction-like: dangerous
        reasons.append("ascii_encoded_payload" + (f" decoded_keywords={decoded_hits}" if decoded_hits else ""))

    if any(p.search(chunk) for p in CODEBLOCK_PATTERNS):
        score += 0.3
        reasons.append("code_block_delimiters")

    hits = keyword_hits(chunk)
    if hits:
        score += min(0.4, 0.05 * len(hits))
        reasons.append(f"injection_keywords={hits}")

    punct_ratio = sum(1 for c in chunk if c in "[]{}()<>;:.,!?") / max(1, len(chunk))
    if punct_ratio > 0.12:
        score += 0.1
        reasons.append(f"high_punctuation_ratio={punct_ratio:.2f}")

    return min(1.0, round(score, 3)), reasons


def sanitize_chunk(chunk: str, risk_threshold: float = RISK_THRESHOLD) -> dict:
    score, reasons = chunk_risk_score(chunk)
    redacted = score >= risk_threshold
    return {
        "text": REDACTED_MARKER if redacted else chunk,
        "redacted": redacted,
        "risk_score": score,
        "reasons": reasons,
    }


if __name__ == "__main__":
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from ingest.chunk import chunk_document
    raw = open(sys.argv[1], encoding="utf-8").read()
    rep = chunk_document(raw, chunk_size=int(os.getenv("CHUNK_SIZE", "400")))
    for i, c in enumerate(rep["chunks"]):
        status = "REDACTED" if c["redacted"] else "ok"
        print(f"chunk {i}: risk={c['risk_score']:.2f} {status} {c['reasons']}")
    print(f"\nredacted {rep['n_redacted']}/{rep['n_chunks']} chunks")
