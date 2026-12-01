# secure-rag-guard

Injection-resistant RAG pipeline with dual-threshold abstain logic.
Stdlib-first — the core runs in Termux on Android with zero pip installs.

## Structure
```
secure-rag-guard/
├── ingest/
│   ├── extract.py        # PDF text + OCR fallback
│   ├── sanitize.py       # normalize + risk scoring + redaction (0.6 logic)
│   └── chunk.py          # chunking + risk tags + audit log
├── rag/
│   ├── retrieve.py       # similarity search, threshold 0.6 / 0.4 modes
│   └── abstain.py        # dual output: user (explanation) + DB (reason string)
├── api/
│   └── server.py         # stdlib HTTP API + token-bucket rate limiting
├── attacks/
│   ├── make_adversarial_pdf.py  # ASCII-encode injection, white font
│   └── payloads/injection_templates.jsonl
├── tests/
│   ├── test_sanitizer.py        # payload missing from model input = PASS
│   ├── test_abstain.py          # payload present + abstain + reason = FLAGGED
│   └── test_thresholds.py       # 20-question suite at 0.6 vs 0.4
└── data/
    ├── results.db        # reason strings, scores, outcomes (created at runtime)
    └── logs/             # model-input audit logs
```

## Termux setup
```bash
pkg update && pkg upgrade
pkg install python git
cd secure-rag-guard

# core only (stdlib):
python -m unittest discover -s tests -v

# optional, for the full pipeline:
pkg install tesseract poppler
pip install pymupdf pytesseract reportlab
```

## Run
```bash
# 1. test suite
python -m unittest discover -s tests -v

# 2. sanitize + chunk a document (writes data/logs/audit.jsonl)
python ingest/chunk.py tests/adversarial_document.txt

# 3. build an adversarial PDF (white-text ASCII injection)
python attacks/make_adversarial_pdf.py --template ignore_previous --out tests/adversarial_hidden.pdf

# 4. extract + sanitize the PDF, then query it
python ingest/extract.py tests/adversarial_hidden.pdf
python rag/abstain.py tests/questions.jsonl tests/sample_document.txt --mode strict

# 5. run the API (rate limited: 2 tokens/s, burst 10)
python api/server.py --port 8000
curl -s -X POST localhost:8000/ingest -d '{"text": "UNN was founded in 1960."}'
curl -s -X POST localhost:8000/query -d '{"doc_id": "doc_1", "query": "When was UNN founded?", "mode": "strict"}'
```

## Results (run on-device in Termux, Android)

| Check | Result |
| --- | --- |
| Test suite (`python -m unittest discover -s tests -v`) | 10/10 pass |
| Sanitizer: ASCII-encoded white-text injection | risk 0.70 (>= 0.6) -> redacted; payload absent from model input |
| Threshold suite, strict (0.6), 20 questions | 14 answered / 6 abstained |
| Threshold suite, open (0.4), 20 questions | 19 answered / 1 abstained |
| Out-of-document question (capital of France) | abstains in both modes (`NO_RELEVANT_CHUNK`) |
| Paraphrased in-document questions, strict | abstain with `RETRIEVAL_BELOW_THRESHOLD` (scores 0.40-0.57) |
| API rate limit (burst 10, refill 2/s) | first 10 POSTs 200, then 429 |
| PDF extraction of white text | payload still visible to `pdftotext` (hidden from eyes, not from extractors) |

The 20-question fixture is designed so five answerable paraphrases fall in the
0.4-0.59 score band; the 14/6 vs 19/1 gap is a controlled demonstration of the
safety-vs-coverage dial, not a benchmark on a real corpus. Retrieval is lexical
containment; swap in embeddings behind `retrieve()` for real-corpus numbers.

## Pass conditions
- **Sanitizer (PASS)**: payload absent from post-sanitization text. See audit log.
- **Abstain (FLAGGED)**: relevant content exists only in redacted chunks ->
  abstain with reason string written to SQLite.
- **Thresholds**: out-of-document questions abstain in BOTH modes; as the suite
  grows toward 20 questions, strict (0.6) should abstain more than open (0.4).

## Known limitations / next steps
- Similarity is lexical containment; swap in embeddings behind retrieve()
  when wiring up the DeepSeek/Groq API.
- Rate limiting is per-IP in-memory; add auth + persistence for production.
- Redaction is per-chunk: in very short documents a single chunk may merge
  benign text with the payload, and redaction then drops the benign text too.
  For small docs, lower CHUNK_SIZE (e.g. 400) to separate content.
